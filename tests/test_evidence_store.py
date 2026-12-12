"""Behavior of the read-only evidence lookups behind the agent's tools. Run: pytest -q

Records are contracts.evidence.EvidenceRecord built in code (tests/conftest.py).
"""
from decimal import Decimal

import pytest
from contracts import evidence as C

from agent.evidence_store import EvidenceStore

CARMAX = "1762278"


@pytest.fixture(scope="module")
def store(evidence_records):
    return EvidenceStore(evidence_records)


def test_get_measures_returns_both_months_oldest_first(store):
    rows = store.get_measures(CARMAX, "late_balance", ["2022-07", "2022-06", "2022-07"])
    assert [r.report_month for r in rows] == ["2022-06", "2022-07"]
    assert [r.reported_value for r in rows] == [Decimal("14433950.26"), Decimal("14018770.88")]


def test_month_without_evidence_is_absent_not_zero(store):
    rows = store.get_measures(CARMAX, "late_count", ["2022-07", "2022-08"])
    assert [r.report_month for r in rows] == ["2022-07"]
    assert store.get_measures(CARMAX, "late_count", ["2022-05"]) == []


def test_unknown_trust_returns_nothing(store):
    assert store.get_measures("0000000", "late_count", ["2022-07"]) == []
    assert store.periods("0000000") == []
    assert store.get_definition("0000000", "late_count") is None


@pytest.mark.parametrize("measure", ["pool_balance", "newly_late_count", "late_share_pct", ""])
def test_only_approved_measures_can_be_requested(store, measure):
    with pytest.raises(ValueError, match="not an approved measure"):
        store.get_measures(CARMAX, measure, ["2022-07"])


@pytest.mark.parametrize("period", ["July 2022", "2022-7", "2022-13", "2022-07; DROP TABLE x"])
def test_malformed_months_are_rejected(store, period):
    with pytest.raises(ValueError, match="YYYY-MM"):
        store.get_measures(CARMAX, "late_count", [period])


def test_records_are_keyed_by_cik_month_measure_and_keep_their_status(store):
    r = store.get_evidence(f"{CARMAX}:2022-07:late_share")
    assert r.status == "reconciled" and r.is_verified and r.unit == "percent"
    held = store.get_evidence("9999999:2022-07:late_share")
    assert held.status == "held" and not held.is_verified
    assert store.get_evidence(f"{CARMAX}:2022-08:late_share") is None


def test_get_definition_comes_from_the_record(store):
    d = store.get_definition(CARMAX, "late_count")
    assert (d.unit, d.report_line, d.rules_version) == ("loans", "74", "rules-v2.e6")
    assert d.definition == "Loans more than 30 days past due"
    assert store.get_definition(CARMAX, "charge_offs") is None


@pytest.mark.parametrize("name, cik", [
    ("CarMax 2019-1", CARMAX),
    ("CarMax Auto Owner Trust 2019-1", CARMAX),
    ("Example 2020-1", "9999999"),
    ("CarMax 2020-1", None),          # no such trust in the evidence
    ("CarMax", None),                 # no series: never guessed
    ("Santander 2019-1", None),
    (None, None),
])
def test_find_cik_matches_lender_and_series(store, name, cik):
    assert store.find_cik(name) == cik


def test_store_refuses_unapproved_duplicate_or_monthless_records(store):
    record = store.get_evidence(f"{CARMAX}:2022-07:late_count")
    with pytest.raises(ValueError, match="duplicate"):
        EvidenceStore([record, record])
    with pytest.raises(ValueError, match="not an approved measure"):
        EvidenceStore([record.model_copy(update={"measure": "pool_balance"})])
    with pytest.raises(ValueError, match="no report_month"):
        EvidenceStore([record.model_copy(update={"report_month": None})])


def test_from_parquet_reads_the_shared_record(evidence_records, tmp_path):
    import pyarrow.parquet as pq
    path = tmp_path / "evidence.parquet"
    pq.write_table(C.to_table(evidence_records), path)
    s = EvidenceStore.from_parquet(path)
    assert s.get_evidence(f"{CARMAX}:2022-07:late_balance").reported_value == Decimal("14018770.88")
    assert s.trusts() == {CARMAX: "CarMax Auto Owner Trust 2019-1", "9999999": "Example Auto Trust 2020-1"}
