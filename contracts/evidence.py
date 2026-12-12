"""The shared evidence record: one row per trust-month and number (late_count, late_balance, late_share).

Everyday picture: a receipt with a fixed layout. Whoever prints it and whoever reads it agree on where the total, the
date and the shop name are, so nobody has to guess or translate.

One model for every part of the app: pipeline/evidence.py writes it, validation/ checks claims against it, the API
returns it and the agent cites it. Rules: docs/validation_spec.md (rules-v2).

Two versions, for two different things:
  schema_version  the layout of this record (field names, types, status words). Changes when a field is added,
                  renamed or retyped.
  rules_version   the rules that produced the numbers (which loans count, tolerances, hold rules), set by the
                  pipeline. Changes when a rule changes. Old records keep theirs, so every number can be traced.

Statuses (only `reconciled` is verified evidence, see EvidenceRecord.is_verified):
  reconciled              our number equals the report's named line within the tolerance
  not_reconciled          both numbers exist and differ beyond the tolerance; both are kept
  no_comparable_evidence  no filing, no such line, or the line measures something else
  held                    a check failed or the rule is not settled; values are kept for audit only
  reported                the filing's own number, not recomputed from the loan file
A held record may carry a provisional computed value that equals the report. It is still not evidence.

difference = computed_value - reported_value. It is null when either value is missing, and when the status is
no_comparable_evidence (the two numbers measure different things, so a difference would mislead).

Storage (Parquet): to_row() / from_row(). Top-level decimals as decimal128(28, 8): exact, at most 8 decimal places
(more is refused, never rounded). `inputs` and `diagnostics` as JSON text, decimals written as strings.

Names in PR #31's first EvidenceRecord -> this record: trust_id = cik, trust_name = trust, period = report_month,
definition_version = rules_version, filing_url = report_url; measure, unit, computed_value, reported_value,
difference, formula, inputs, report_line, status and reason keep their names.
"""
import json
from decimal import Decimal
from typing import Annotated, Literal

import pyarrow as pa
from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator

SCHEMA_VERSION = "evidence-record-v1"

RECONCILED, NOT_RECONCILED, NO_COMPARABLE_EVIDENCE, HELD, REPORTED = (
    "reconciled", "not_reconciled", "no_comparable_evidence", "held", "reported")
Status = Literal["reconciled", "not_reconciled", "no_comparable_evidence", "held", "reported"]
Measure = Literal["late_count", "late_balance", "late_share"]
UNITS = {"late_count": "loans", "late_balance": "USD", "late_share": "percent"}

# docs/validation_spec.md section 1: each reason code belongs to one status
REASON_CODES = {
    RECONCILED: {"EXACT", "ROUNDED"},
    NOT_RECONCILED: {"VALUE_MISMATCH"},
    NO_COMPARABLE_EVIDENCE: {"FILING_MISSING", "LINE_NOT_FOUND", "NOT_COMPARABLE", "NOT_SUPPORTED", "FIELD_ABSENT"},
    HELD: {"PERIOD_MISMATCH", "AUDIT_FAILED", "INPUT_INCOMPLETE", "INPUTS_NOT_RECONCILED", "DEFINITION_UNRESOLVED"},
    REPORTED: {"REPORTED_ONLY"},
}
PLACES = Decimal("0.00000001")      # 8 decimal places: what decimal128(28, 8) keeps


def _exact(v):
    """Decimals only from Decimal, int or text: a float may already have lost digits."""
    if isinstance(v, float):
        raise ValueError("give exact numbers as Decimal or text, not float")
    return v


Exact = Annotated[Decimal, BeforeValidator(_exact)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Loans(_Strict):
    """A number of loans and what they owe together."""
    loans: int
    balance: Exact


class Inputs(_Strict):
    """What the number was built from: counts from the loan file and the report lines it used. Every field optional:
    a record has only the ones that apply to it."""
    # loan file (Ex. 102), all 3 measures
    loan_rows: int | None = None
    loan_file_period_end: str | None = None                  # as the loan file states it, MM-DD-YYYY
    late_groups: dict[str, Loans] | None = None              # 31-60, 61-90, 91-120, 121+ days (count and balance)
    late_loans_owing_zero_or_less: int | None = None
    late_loans_below_zero: Loans | None = None               # late, in the pool, balance below $0 (counted)
    pool_loans_below_zero: Loans | None = None               # any loan in the pool with a balance below $0
    late_status_but_zero_balance_code_not_counted: Loans | None = None
    loans_in_pool_with_empty_days_late: Loans | None = None
    loans_in_pool_with_empty_balance: int | None = None
    # only when a month check failed
    repeated_loan_numbers: int | None = None
    empty_loan_numbers: int | None = None
    loan_file_period_values: int | None = None
    loans_without_period: int | None = None
    # late_share only
    late_balance: Exact | None = None
    report_pool_balance: Exact | None = None
    report_pool_balance_text: str | None = None
    loan_file_pool_balance: Exact | None = None
    share_with_loan_file_pool: Exact | None = None


class Diagnostic(_Strict):
    """Another reading of a rule the team has not settled, calculated for audit only. Never an approved answer."""
    label: str
    computed_value: Exact | None
    difference: Exact | None                                 # computed_value - the record's reported_value
    matches_report: bool | None


class EvidenceRecord(_Strict):
    schema_version: str = SCHEMA_VERSION
    # which trust-month
    cik: str
    trust: str | None
    lender: str | None
    seq: int                                                 # the trust's loan-file number (1 = first month)
    report_month: str | None                                 # YYYY-MM
    report_date: str | None
    amended: bool = False
    # which number, and how it is calculated
    measure: Measure
    definition: str
    formula: str
    unit: Literal["loans", "USD", "percent"]
    computed_value: Exact | None                             # from the loan file
    inputs: Inputs
    # the report side (servicer report, 10-D Ex. 99.1)
    reported_value: Exact | None
    report_line: str | None                                  # e.g. 74e (CarMax), 85 (Santander)
    report_method: str | None                                # one line, or a sum of several lines
    report_text: str | None                                  # the report words the number was read from
    # the comparison
    tolerance: str | None
    difference: Exact | None
    status: Status
    reason_code: str
    reason: str
    explanation: str | None = None                           # a possible cause of a gap: a hypothesis, not proven
    gap_kind: str | None = None
    diagnostics: list[Diagnostic] = []
    # what late_share divides by (late_share only)
    denominator_amount: Exact | None = None
    denominator_source: str | None = None
    denominator_basis: str | None = None                     # end of period / beginning of period
    report_share_basis: str | None = None                    # the basis of the report's own percent
    loan_file_pool_balance: Exact | None = None
    pool_check: Literal["reconciled", "not_reconciled", "held"] | None = None
    pool_difference: Exact | None = None
    # where it came from
    report_url: str | None
    report_accession: str | None
    loan_url: str | None
    loan_accession: str | None
    rules_version: str
    code_hash: str | None = None
    run_id: str | None = None
    checked_at: str | None = None

    @property
    def is_verified(self):
        """True only for `reconciled`. A consumer must not cite any other record as support for a claim."""
        return self.status == RECONCILED

    @model_validator(mode="after")
    def _consistent(self):
        if self.reason_code not in REASON_CODES[self.status]:
            raise ValueError(f"reason_code {self.reason_code} does not belong to status {self.status}")
        if self.unit != UNITS[self.measure]:
            raise ValueError(f"{self.measure} is measured in {UNITS[self.measure]}, not {self.unit}")
        both = self.computed_value is not None and self.reported_value is not None
        if self.status in (RECONCILED, NOT_RECONCILED) and not both:
            raise ValueError(f"{self.status} needs both computed_value and reported_value")
        if self.status == REPORTED and self.computed_value is not None:
            raise ValueError("reported means not recomputed: computed_value must be null")
        if self.status == NO_COMPARABLE_EVIDENCE or not both:
            if self.difference is not None:
                raise ValueError("difference must be null when a value is missing or the numbers are not comparable")
        elif self.difference != self.computed_value - self.reported_value:
            raise ValueError("difference must equal computed_value - reported_value")
        for f in DECIMAL_COLUMNS:
            v = getattr(self, f)
            if v is not None and v != v.quantize(PLACES):
                raise ValueError(f"{f} has more than 8 decimal places; Parquet would round it")
        return self


# ---------------------------------------------------------------- storage

DEC = pa.decimal128(28, 8)
DECIMAL_COLUMNS = ("computed_value", "reported_value", "difference", "denominator_amount", "loan_file_pool_balance",
                   "pool_difference")
JSON_COLUMNS = ("inputs", "diagnostics")
PARQUET_SCHEMA = pa.schema([
    ("schema_version", pa.string()),
    ("cik", pa.string()), ("trust", pa.string()), ("lender", pa.string()), ("seq", pa.int32()),
    ("report_month", pa.string()), ("report_date", pa.string()), ("amended", pa.bool_()),
    ("measure", pa.string()), ("definition", pa.string()), ("formula", pa.string()), ("unit", pa.string()),
    ("computed_value", DEC), ("inputs", pa.string()),
    ("reported_value", DEC), ("report_line", pa.string()), ("report_method", pa.string()), ("report_text", pa.string()),
    ("tolerance", pa.string()), ("difference", DEC), ("status", pa.string()), ("reason_code", pa.string()),
    ("reason", pa.string()), ("explanation", pa.string()), ("gap_kind", pa.string()), ("diagnostics", pa.string()),
    ("denominator_amount", DEC), ("denominator_source", pa.string()), ("denominator_basis", pa.string()),
    ("report_share_basis", pa.string()), ("loan_file_pool_balance", DEC), ("pool_check", pa.string()),
    ("pool_difference", DEC),
    ("report_url", pa.string()), ("report_accession", pa.string()), ("loan_url", pa.string()),
    ("loan_accession", pa.string()),
    ("rules_version", pa.string()), ("code_hash", pa.string()), ("run_id", pa.string()), ("checked_at", pa.string()),
])


def to_row(rec):
    """EvidenceRecord -> one Parquet row (dict). Decimals exact; inputs and diagnostics as JSON text."""
    row = rec.model_dump(exclude={"inputs", "diagnostics"})
    row["inputs"] = rec.inputs.model_dump_json(exclude_none=True)
    row["diagnostics"] = json.dumps([d.model_dump(mode="json") for d in rec.diagnostics]) if rec.diagnostics else None
    for c in DECIMAL_COLUMNS:
        row[c] = None if row[c] is None else row[c].quantize(PLACES)
    return row


def from_row(row):
    """One Parquet row (dict) -> EvidenceRecord, checked again on the way in."""
    row = dict(row)
    row["inputs"] = json.loads(row.get("inputs") or "{}")
    row["diagnostics"] = json.loads(row.get("diagnostics") or "[]")
    return EvidenceRecord.model_validate(row)


def to_table(records):
    return pa.Table.from_pylist([to_row(r) for r in records], schema=PARQUET_SCHEMA)


def read_parquet(path):
    import pyarrow.parquet as pq
    return [from_row(r) for r in pq.read_table(path).to_pylist()]
