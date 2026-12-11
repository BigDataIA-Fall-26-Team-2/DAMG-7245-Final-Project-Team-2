"""Behavior of the read-only evidence lookups behind the agent's tools. Run: pytest -q"""
from decimal import Decimal

import pytest

from agent.evidence_store import EvidenceStore
from validation.definitions import DEFINITIONS

CARMAX = "1762278"


@pytest.fixture(scope="module")
def store():
    return EvidenceStore.from_carmax_sample()


def test_get_measures_returns_both_months_oldest_first(store):
    rows = store.get_measures(CARMAX, "late_balance", ["2022-07", "2022-06", "2022-07"])
    assert [r.period for r in rows] == ["2022-06", "2022-07"]
    assert [r.reported_value for r in rows] == [Decimal("14433950.26"), Decimal("14018770.88")]


def test_month_without_evidence_is_absent_not_zero(store):
    rows = store.get_measures(CARMAX, "late_count", ["2022-07", "2022-08"])
    assert [r.period for r in rows] == ["2022-07"]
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


def test_get_evidence_traces_a_share_to_its_inputs(store):
    r = store.get_evidence(f"{CARMAX}:2022-07:late_share")
    assert r.status == "reconciled" and r.report_line == "74f"
    assert r.inputs == {"late_balance": Decimal("14018770.88"), "pool_balance": Decimal("234449903.54")}
    assert store.get_evidence(f"{CARMAX}:2022-08:late_share") is None


def test_get_definition_returns_the_reviewed_definition(store):
    assert store.get_definition(CARMAX, "late_share") is DEFINITIONS["late_share"]
    assert store.get_definition(CARMAX, "charge_offs") is None


def test_store_refuses_unapproved_or_duplicate_records(store):
    record = store.get_evidence(f"{CARMAX}:2022-07:late_count")
    with pytest.raises(ValueError, match="duplicate"):
        EvidenceStore([record, record])
    with pytest.raises(ValueError, match="not an approved measure"):
        EvidenceStore([record.model_copy(update={"measure": "pool_balance"})])
