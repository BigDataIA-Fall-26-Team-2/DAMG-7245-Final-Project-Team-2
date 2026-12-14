"""Data contracts between the shared evidence record and agent/ (README 5.7 stage 6). Run: pytest -q

The agent serves contracts.evidence.EvidenceRecord, the record pipeline/evidence.py writes (PR #32),
with its measure names and units (late_count is in "loans"), so the API, agent and UI never give one
measure name two meanings. The CarMax values in the test records are checked against the
hand-recorded certificate sample, not against the code under test.
"""
import json
import typing
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agent.evaluate import label_fields
from agent.evidence_store import MEASURES, EvidenceStore, evidence_id
from agent.schemas import ClaimMeasure, ClaimUnit, StructuredClaim
from contracts.evidence import UNITS, EvidenceRecord, Measure
from validation.claims import load
from validation.demo import SAMPLE

RAW = json.loads(SAMPLE.read_text())
SAMPLE_FIELD = {"late_count": "late_count_line74", "late_balance": "late_balance_line74",
                "late_share": "late_share_line74f"}
CARMAX = str(RAW["trust_id"])


@pytest.fixture(scope="module")
def store(evidence_records):
    return EvidenceStore(evidence_records)


# ---------- evidence records served by the agent ----------

def served_records(store):
    """Every record reachable through the public lookups the tools use."""
    return [r for t in store.trusts() for m in MEASURES for r in store.get_measures(t, m, store.periods(t))]


def test_every_record_is_a_valid_shared_evidence_record(store):
    for r in served_records(store):
        assert isinstance(r, EvidenceRecord)
        EvidenceRecord.model_validate(r.model_dump())      # round-trips through the contract


def test_store_measures_and_units_are_the_contracts(store):
    assert set(MEASURES) == set(typing.get_args(Measure))
    for r in served_records(store):
        assert r.unit == UNITS[r.measure]


def test_carmax_test_records_equal_the_hand_recorded_certificates(store):
    assert set(RAW["months"]) == set(store.periods(CARMAX))
    for period, month in RAW["months"].items():
        for measure, field in SAMPLE_FIELD.items():
            r = store.get_evidence(f"{CARMAX}:{period}:{measure}")
            assert r.reported_value == Decimal(month[field]) and r.is_verified


def test_evidence_ids_are_unique_and_resolve_to_their_record(store, evidence_records):
    records = served_records(store)
    keys = [evidence_id(r) for r in records]
    assert len(records) == len(evidence_records) == len(set(keys))
    assert all(store.get_evidence(k) is r for k, r in zip(keys, records))


# ---------- structured claim (model and rules output) ----------

def test_claim_measures_and_units_follow_the_contract():
    assert set(typing.get_args(ClaimMeasure)) == set(typing.get_args(Measure)) | {"delinquency"}
    assert set(typing.get_args(ClaimUnit)) == set(UNITS.values()) | {"points"}


def test_every_labeled_claim_fits_the_structured_claim():
    """The labeled set is graded field by field against StructuredClaim (README 5.7); its unit
    "count" is read as "loans"."""
    for c in load():
        StructuredClaim(**label_fields(c), trust=c.trust, source="rules")


VALID = dict(trust="CarMax 2019-1", measure="late_balance", kind="change", from_period="2022-06",
             to_period="2022-07", direction="down", value="415179.38", unit="USD", source="llm")


def test_valid_claim_keeps_the_value_as_an_exact_decimal():
    assert StructuredClaim(**VALID).value == Decimal("415179.38")


@pytest.mark.parametrize("change", [
    {"measure": "charge_offs"},                           # not an approved measure
    {"unit": "dollars"},                                  # unit outside the allowed list
    {"unit": "count"},                                    # the shared record says "loans"
    {"direction": "sideways"},
    {"value": "-4"},                                      # a change size is never negative
    {"value": "about four"},
    {"from_period": "2022-13"},                           # not a real month
    {"from_period": "July 2022"},
    {"period": "2022-07"},                                # a change claim has no single period
    {"source": "guess"},
])
def test_invalid_claims_are_rejected(change):
    with pytest.raises(ValidationError):
        StructuredClaim(**{**VALID, **change})


def test_level_claim_cannot_carry_a_direction_or_a_month_range():
    level = dict(trust="CarMax 2019-1", measure="late_count", kind="level", period="2022-07",
                 value="1335", unit="loans", source="rules")
    StructuredClaim(**level)
    for extra in ({"direction": "up"}, {"from_period": "2022-06"}):
        with pytest.raises(ValidationError):
            StructuredClaim(**{**level, **extra})


def test_quoted_words_must_appear_exactly_in_the_sentence():
    sentence = "The late balance fell by $415,179.38 in July."
    assert StructuredClaim(**VALID, quoted_words=["late balance", "fell"]).quotes_appear_in(sentence)
    assert not StructuredClaim(**VALID, quoted_words=["delinquent dollars"]).quotes_appear_in(sentence)
    assert not StructuredClaim(**VALID, quoted_words=[""]).quotes_appear_in(sentence)
