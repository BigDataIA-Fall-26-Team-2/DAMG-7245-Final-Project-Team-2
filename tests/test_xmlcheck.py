"""Tests for the typed converter (parse.py) and the independent strict check (xmlcheck.py).

The check must PASS on a faithful conversion and FAIL on every kind of planted mistake; the converter must refuse
anything it cannot store exactly. Run:  .conda-env/python.exe -m pytest -q tests
"""
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pipeline import parse, xmlcheck

FIX = Path(__file__).parent / "fixtures"
CONST = {"cik": "1", "seq": "1", "loan_accession": "0000000001-26-000001"}


def xml(loans, root_extra=""):
    body = "".join("<assets>" + "".join(f"<{t}>{v}</{t}>" for t, v in loan) + "</assets>" for loan in loans)
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<assetData xmlns="http://www.sec.gov/edgar/document/absee/autoloan/assetdata">{root_extra}{body}'
            "</assetData>").encode()


LOANS = [
    [("assetNumber", "L1"), ("reportingPeriodBeginningDate", "06-01-2022"), ("reportingPeriodEndingDate", "06-30-2022"),
     ("originalLoanAmount", "33865.00000000"), ("obligorCreditScore", "NONE"), ("subvented", "1"), ("subvented", "2"),
     ("scheduledInterestAmount", "12.34567891"), ("vehicleModelName", "CRUZE ")],
    [("assetNumber", "L2"), ("reportingPeriodBeginningDate", "06-01-2022"), ("reportingPeriodEndingDate", "06-30-2022"),
     ("originalLoanAmount", "-999999999999.99999999"), ("obligorCreditScore", "538 "), ("subvented", "0"),
     ("modificationTypeCode", "1"), ("modificationTypeCode", "3"), ("modificationTypeCode", "4"),
     ("currentDelinquencyStatus", "45")],
    [("assetNumber", "L3"), ("reportingPeriodBeginningDate", "06-01-2022"), ("reportingPeriodEndingDate", "06-30-2022"),
     ("originalLoanAmount", "0.01"), ("obligorCreditScore", "681.5"), ("vehicleModelYear", "2012")],
]


def convert(tmp_path, data, name="m"):
    src = tmp_path / f"{name}.xml"
    src.write_bytes(data)
    out = tmp_path / f"{name}.parquet"
    parse.parse_ex102(src, out, CONST)
    return src, out


def test_sec_sample_converts_and_passes(tmp_path):
    out = tmp_path / "s.parquet"
    rows, tags = parse.parse_ex102(FIX / "sec_sample_autoloan.xml", out, CONST)
    assert (rows, tags) == (1, 72)
    t = pq.read_table(out).to_pylist()[0]
    assert t["originalLoanAmount"] == Decimal("-999999999999.99999999")
    assert t["obligorCreditScore"] is None and t["obligorCreditScore_text"] == "a"
    assert t["vehicleModelYear"] is None and t["vehicleModelYear_text"] == "a"
    assert xmlcheck.check(FIX / "sec_sample_autoloan.xml", out, CONST)["status"] == "PASS"


def test_repeats_words_spaces_and_decimals_are_kept(tmp_path):
    src, out = convert(tmp_path, xml(LOANS))
    rows = pq.read_table(out).to_pylist()
    assert rows[0]["subvented"] == ["1", "2"]
    assert rows[1]["modificationTypeCode"] == ["1", "3", "4"]
    assert rows[0]["obligorCreditScore"] is None and rows[0]["obligorCreditScore_text"] == "NONE"
    assert rows[1]["obligorCreditScore"] == Decimal("538") and rows[1]["obligorCreditScore_text"] is None
    assert rows[2]["obligorCreditScore"] == Decimal("681.5")
    assert rows[0]["scheduledInterestAmount"] == Decimal("12.34567891")
    assert rows[0]["vehicleModelName"] == "CRUZE "                   # text kept character for character
    assert rows[2]["subvented"] is None and rows[2]["currentDelinquencyStatus"] is None   # absent stays empty
    assert pq.read_schema(out).names == parse.schema(CONST).names    # same columns for every month
    report = xmlcheck.check(src, out, CONST)
    assert report["status"] == "PASS", report["differences_by_column"]
    assert report["totals"]["originalLoanAmount"]["xml"] == str(Decimal("33865") + Decimal("-999999999999.99999999")
                                                                + Decimal("0.01"))


def _tamper(table, col, row, value):
    vals = table[col].to_pylist()
    vals[row] = value
    return table.set_column(table.schema.get_field_index(col), col, pa.array(vals, table.schema.field(col).type))


TAMPERS = {
    "one cent-fraction off": lambda t: _tamper(t, "scheduledInterestAmount", 0, Decimal("12.34567892")),
    "list value dropped": lambda t: _tamper(t, "subvented", 0, ["2"]),
    "list order changed": lambda t: _tamper(t, "modificationTypeCode", 1, ["3", "1", "4"]),
    "word lost": lambda t: _tamper(t, "obligorCreditScore_text", 0, None),
    "text space trimmed": lambda t: _tamper(t, "vehicleModelName", 0, "CRUZE"),
    "value where XML has none": lambda t: _tamper(t, "currentDelinquencyStatus", 0, 30),
    "integer changed": lambda t: _tamper(t, "currentDelinquencyStatus", 1, 46),
    "constant wrong": lambda t: _tamper(t, "cik", 2, "2"),
    "last row deleted": lambda t: t.slice(0, 2),
    "row duplicated": lambda t: pa.concat_tables([t, t.slice(2, 1)]),
    "rows swapped": lambda t: pa.concat_tables([t.slice(1, 1), t.slice(0, 1), t.slice(2, 1)]),
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_check_catches_planted_mistakes(tmp_path, name):
    src, out = convert(tmp_path, xml(LOANS))
    pq.write_table(TAMPERS[name](pq.read_table(out)), out)
    report = xmlcheck.check(src, out, CONST)
    assert report["status"] == "FAIL" and report["differences"] > 0


def test_check_fails_old_style_conversion(tmp_path):
    """What the old converter did: floats for numbers, last value wins for repeats, words dropped."""
    src = tmp_path / "m.xml"
    src.write_bytes(xml(LOANS))
    old = pa.table({"assetNumber": ["L1", "L2", "L3"], "originalLoanAmount": [33865.0, -999999999999.99999999, 0.01],
                    "subvented": ["2", "0", None], "obligorCreditScore": [None, 538.0, 681.5]})
    pq.write_table(old, tmp_path / "old.parquet")
    report = xmlcheck.check(src, tmp_path / "old.parquet")
    problems = " ".join(report["differences_by_column"])
    assert report["status"] == "FAIL"
    assert "stored as approximate float" in problems and "repeated but column holds one value" in problems
    assert "tag has no column" in problems


BAD_FILES = {
    "unknown tag": xml([[("assetNumber", "L1"), ("madeUpTag", "1")]]),
    "single tag repeated": xml([[("assetNumber", "L1"), ("originalLoanAmount", "1"), ("originalLoanAmount", "2")]]),
    "word in amount": xml([[("assetNumber", "L1"), ("originalLoanAmount", "NONE")]]),
    "nine decimal places": xml([[("assetNumber", "L1"), ("originalLoanAmount", "1.123456789")]]),
    "thirteen digits": xml([[("assetNumber", "L1"), ("originalLoanAmount", "1234567890123")]]),
    "decimal in whole-number field": xml([[("assetNumber", "L1"), ("originalLoanTerm", "60.5")]]),
    "exponent": xml([[("assetNumber", "L1"), ("originalLoanAmount", "1e3")]]),
    "tag outside a loan": xml([[("assetNumber", "L1")]], root_extra="<assetNumber>X</assetNumber>"),
    "nested tag": xml([[("assetNumber", "L1"), ("subvented", "<x>1</x>")]]),
    "attribute": xml([[("assetNumber", "L1")]]).replace(b"<assetNumber>", b'<assetNumber a="1">'),
}


@pytest.mark.parametrize("name", sorted(BAD_FILES))
def test_converter_refuses_what_it_cannot_store_exactly(tmp_path, name):
    src = tmp_path / "bad.xml"
    src.write_bytes(BAD_FILES[name])
    out = tmp_path / "bad.parquet"
    with pytest.raises(parse.ConversionError):
        parse.parse_ex102(src, out, CONST)
    assert not out.exists() and not out.with_suffix(".parquet.part").exists()


def test_duplicate_ids_and_missing_required_are_warnings(tmp_path):
    loans = [[("assetNumber", "L1"), ("originalLoanAmount", "1")], [("assetNumber", "L1"), ("originalLoanAmount", "2")],
             [("originalLoanAmount", "3")]]
    src, out = convert(tmp_path, xml(loans))
    report = xmlcheck.check(src, out, CONST)
    assert report["status"] == "PASS"                     # conversion is faithful; the source has problems
    assert report["warnings"]["duplicate_loan_ids"] == 1
    assert report["warnings"]["loans_missing_required"]["assetNumber"] == 1
    assert pq.read_table(out).num_rows == 3               # both copies of L1 kept, nothing merged


def test_batches_and_compressed_input(tmp_path, monkeypatch):
    monkeypatch.setattr(parse, "BATCH_ROWS", 2)           # 3 loans -> 2 row groups
    data = xml(LOANS)
    zst = tmp_path / "m.xml.zst"
    zst.write_bytes(pa.Codec("zstd").compress(data, asbytes=True))
    out = tmp_path / "z.parquet"
    with pa.input_stream(str(zst), compression="zstd") as f:
        assert parse.parse_ex102(f, out, CONST)[0] == 3
    assert pq.ParquetFile(out).num_row_groups == 2
    src, plain = convert(tmp_path, data)
    assert pq.read_table(out).equals(pq.read_table(plain))
    with pa.input_stream(str(zst), compression="zstd") as f:
        assert xmlcheck.check(f, out, CONST)["status"] == "PASS"
