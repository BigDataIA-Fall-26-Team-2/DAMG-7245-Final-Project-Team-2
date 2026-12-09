"""Stream-parse an ABS-EE EX-102 auto-loan XML file into a typed Parquet table (one row per loan for that month).

Types follow the SEC's sample auto-loan file (tests/fixtures/sec_sample_autoloan.xml), which writes amounts, rates
and percentages with up to 12 digits before the point and 8 after (-999999999999.99999999):
  - those fields are stored as exact decimals, DECIMAL(20,8), never as approximate floating-point numbers;
  - whole-number fields (terms, counts, delinquency days, model year) are int64;
  - everything else (dates, codes, names, true/false flags) is kept as text exactly as filed.
Nothing is dropped or guessed:
  - a tag a lender repeats inside one loan (subvented, modificationTypeCode) is stored as a list, in filed order;
  - a word in a field the SEC defines as text but we store as a number (credit score "NONE") goes to <field>_text;
  - spaces around a number are not part of the number ("538 " is stored as 538);
  - an unknown tag, an unexpected repeat, an attribute, or a value that does not fit its type exactly
    (for example 9 digits after the point) stops the conversion with ConversionError, so the month fails loudly.
Rows are written in batches, so memory stays bounded however large the file is.
Every file gets the same columns in the same order (tags a month does not use are empty), so months stack cleanly.
"""
import re
from xml.etree.ElementTree import iterparse

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

# All 72 Schedule AL auto-loan tags, in the order of the SEC sample file.
TAGS = [
    "assetTypeNumber", "assetNumber", "reportingPeriodBeginningDate", "reportingPeriodEndingDate", "originatorName",
    "originationDate", "originalLoanAmount", "originalLoanTerm", "loanMaturityDate", "originalInterestRatePercentage",
    "interestCalculationTypeCode", "originalInterestRateTypeCode", "originalInterestOnlyTermNumber",
    "originalFirstPaymentDate", "underwritingIndicator", "gracePeriodNumber", "paymentTypeCode", "subvented",
    "vehicleManufacturerName", "vehicleModelName", "vehicleNewUsedCode", "vehicleModelYear", "vehicleTypeCode",
    "vehicleValueAmount", "vehicleValueSourceCode", "obligorCreditScoreType", "obligorCreditScore",
    "obligorIncomeVerificationLevelCode", "obligorEmploymentVerificationCode", "coObligorIndicator",
    "paymentToIncomePercentage", "obligorGeographicLocation", "assetAddedIndicator", "remainingTermToMaturityNumber",
    "reportingPeriodModificationIndicator", "servicingAdvanceMethodCode", "reportingPeriodBeginningLoanBalanceAmount",
    "nextReportingPeriodPaymentAmountDue", "reportingPeriodInterestRatePercentage", "nextInterestRatePercentage",
    "servicingFeePercentage", "servicingFlatFeeAmount", "otherServicerFeeRetainedByServicer",
    "otherAssessedUncollectedServicerFeeAmount", "scheduledInterestAmount", "scheduledPrincipalAmount",
    "otherPrincipalAdjustmentAmount", "reportingPeriodActualEndBalanceAmount", "reportingPeriodScheduledPaymentAmount",
    "totalActualAmountPaid", "actualInterestCollectedAmount", "actualPrincipalCollectedAmount",
    "actualOtherCollectedAmount", "servicerAdvancedAmount", "interestPaidThroughDate", "zeroBalanceEffectiveDate",
    "zeroBalanceCode", "currentDelinquencyStatus", "primaryLoanServicerName", "mostRecentServicingTransferReceivedDate",
    "assetSubjectDemandIndicator", "assetSubjectDemandStatusCode", "repurchaseAmount", "demandResolutionDate",
    "repurchaserName", "repurchaseReplacementReasonCode", "chargedoffPrincipalAmount", "recoveredAmount",
    "modificationTypeCode", "paymentExtendedNumber", "repossessedIndicator", "repossessedProceedsAmount",
]

DECIMAL = pa.decimal128(20, 8)
# Written as -999999999999.99999999 in the SEC sample. obligorCreditScore is text in the SEC sample but holds
# numbers with a half point (CarMax "681.5"), so it is a decimal too.
DECIMAL_FIELDS = {
    "originalLoanAmount", "originalInterestRatePercentage", "vehicleValueAmount", "obligorCreditScore",
    "paymentToIncomePercentage", "reportingPeriodBeginningLoanBalanceAmount", "nextReportingPeriodPaymentAmountDue",
    "reportingPeriodInterestRatePercentage", "nextInterestRatePercentage", "servicingFeePercentage",
    "servicingFlatFeeAmount", "otherServicerFeeRetainedByServicer", "otherAssessedUncollectedServicerFeeAmount",
    "scheduledInterestAmount", "scheduledPrincipalAmount", "otherPrincipalAdjustmentAmount",
    "reportingPeriodActualEndBalanceAmount", "reportingPeriodScheduledPaymentAmount", "totalActualAmountPaid",
    "actualInterestCollectedAmount", "actualPrincipalCollectedAmount", "actualOtherCollectedAmount",
    "servicerAdvancedAmount", "repurchaseAmount", "chargedoffPrincipalAmount", "recoveredAmount",
    "repossessedProceedsAmount",
}
INT_FIELDS = {
    "originalLoanTerm", "originalInterestOnlyTermNumber", "gracePeriodNumber", "remainingTermToMaturityNumber",
    "currentDelinquencyStatus", "paymentExtendedNumber", "vehicleModelYear",
}
# Text in the SEC sample ("a"), stored as numbers for analysis; any word a lender writes there is kept in <tag>_text.
TEXT_ALLOWED = {"obligorCreditScore", "vehicleModelYear"}
# Tags lenders repeat inside one loan (seen in real filings): kept as lists in filed order.
LIST_FIELDS = {"subvented", "modificationTypeCode"}

NUMBER = re.compile(r"-?\d+(\.\d+)?")
BATCH_ROWS = 20_000


class ConversionError(ValueError):
    """The file holds something this converter cannot store exactly. The month must not be published."""


def _type(tag):
    if tag in LIST_FIELDS:
        return pa.list_(pa.string())
    if tag in DECIMAL_FIELDS:
        return DECIMAL
    if tag in INT_FIELDS:
        return pa.int64()
    return pa.string()


def schema(extra_cols=()):
    fields = []
    for tag in TAGS:
        fields.append(pa.field(tag, _type(tag)))
        if tag in TEXT_ALLOWED:
            fields.append(pa.field(tag + "_text", pa.string()))
    fields += [pa.field(k, pa.string()) for k in extra_cols]
    return pa.schema(fields)


def _number_column(tag, values, first_row):
    nums, words = [], []
    for i, v in enumerate(values):
        s = None if v is None else v.strip()
        if not s:
            nums.append(None)
            words.append(None)
        elif NUMBER.fullmatch(s):
            nums.append(s)
            words.append(None)
        elif tag in TEXT_ALLOWED:
            nums.append(None)
            words.append(v)
        else:
            raise ConversionError(f"row {first_row + i}: <{tag}> holds {v!r}, which is not a number")
    try:
        arr = pc.cast(pa.array(nums, pa.string()), _type(tag))   # Arrow refuses any cast that would lose digits
    except pa.ArrowInvalid as e:
        raise ConversionError(f"<{tag}> has a value that does not fit {_type(tag)} exactly: {e}") from None
    return arr, (pa.array(words, pa.string()) if tag in TEXT_ALLOWED else None)


def _batch(loans, first_row, sch, extra):
    cols = []
    for tag in TAGS:
        vals = [loan.get(tag) for loan in loans]               # each: list of texts, or None if the tag is absent
        if tag in LIST_FIELDS:
            cols.append(pa.array(vals, pa.list_(pa.string())))
            continue
        single = []
        for i, v in enumerate(vals):
            if v is not None and len(v) > 1:
                raise ConversionError(f"row {first_row + i}: <{tag}> appears {len(v)} times in one loan")
            single.append(None if v is None else v[0])
        if tag in DECIMAL_FIELDS or tag in INT_FIELDS:
            arr, words = _number_column(tag, single, first_row)
            cols.append(arr)
            if words is not None:
                cols.append(words)
        else:
            cols.append(pa.array(single, pa.string()))
    cols += [pa.array([v] * len(loans), pa.string()) for v in extra.values()]
    return pa.Table.from_arrays(cols, schema=sch)


def parse_ex102(source, out_path, extra_cols=None):
    """source: path or binary file object (e.g. a zstd stream). Returns (rows, distinct tags present).
    extra_cols: dict of constant text columns to add (cik, seq, loan_accession...)."""
    extra = dict(extra_cols or {})
    sch = schema(extra)
    known = set(TAGS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".parquet.part")
    rows, seen, loans, cur = 0, set(), [], {}
    try:
        with pq.ParquetWriter(tmp, sch, compression="zstd") as writer:
            for _, el in iterparse(source if hasattr(source, "read") else str(source), events=("end",)):
                tag = el.tag.rsplit("}", 1)[-1]
                if tag == "assets":
                    # every tag collected for this loan must be a direct child of this <assets>
                    if len(el) != sum(len(v) for v in cur.values()):
                        raise ConversionError(f"row {rows + len(loans)}: tags outside a loan or nested inside a field")
                    loans.append(cur)
                    cur = {}
                    el.clear()
                    if len(loans) == BATCH_ROWS:
                        writer.write_table(_batch(loans, rows, sch, extra))
                        rows += len(loans)
                        loans = []
                elif tag != "assetData":
                    if tag not in known:
                        raise ConversionError(f"row {rows + len(loans)}: unknown tag <{tag}>")
                    if el.attrib:
                        raise ConversionError(f"row {rows + len(loans)}: <{tag}> has attributes {dict(el.attrib)}")
                    cur.setdefault(tag, []).append(el.text)
                    seen.add(tag)
            if cur:
                raise ConversionError("file ends inside a loan")
            if loans:
                writer.write_table(_batch(loans, rows, sch, extra))
                rows += len(loans)
        tmp.replace(out_path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return rows, len(seen)
