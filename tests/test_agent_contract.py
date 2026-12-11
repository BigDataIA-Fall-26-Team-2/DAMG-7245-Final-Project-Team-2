"""Data contracts between validation/ (M1) and agent/ (README 5.7 stage 6). Run: pytest -q

The agent must serve the same measure names, units, report lines and values as the shared
contract, so the API, agent and UI never give one measure name two meanings (PR #31 review).
Expected values are read from the hand-recorded sample file, not from the code under test.
"""
import json
import typing
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agent.evidence_store import EvidenceStore, evidence_id
from agent.schemas import ClaimMeasure, StructuredClaim
from validation.claims import load
from validation.definitions import DEFINITIONS
from validation.demo import SAMPLE
from validation.evidence import EvidenceRecord

RAW = json.loads(SAMPLE.read_text())
SAMPLE_FIELD = {"late_count": "late_count_line74", "late_balance": "late_balance_line74",
                "late_share": "late_share_line74f"}


# ---------- evidence records served by the agent ----------

def served_records(store):
    """Every record reachable through the public lookups the tools use."""
    return [r for t in store.trusts() for m in DEFINITIONS
            for r in store.get_measures(t, m, store.periods(t))]


def test_every_record_is_a_valid_shared_evidence_record():
    for r in served_records(EvidenceStore.from_carmax_sample()):
        EvidenceRecord.model_validate(r.model_dump())      # round-trips through the contract


def test_records_cover_exactly_the_approved_measures_and_sample_months():
    store = EvidenceStore.from_carmax_sample()
    assert store.trusts() == {RAW["trust_id"]: RAW["trust_name"]}
    assert store.periods(RAW["trust_id"]) == sorted(RAW["months"])
    for p in RAW["months"]:
        got = {r.measure for m in DEFINITIONS for r in store.get_measures(RAW["trust_id"], m, [p])}
        assert got == set(DEFINITIONS)


def test_units_report_lines_and_version_match_the_definitions():
    for r in served_records(EvidenceStore.from_carmax_sample()):
        d = DEFINITIONS[r.measure]
        assert r.unit == d.unit
        assert d.report_line.startswith(r.report_line)
        assert r.definition_version == d.version


def test_reported_values_and_filing_links_equal_the_hand_recorded_certificates():
    store = EvidenceStore.from_carmax_sample()
    for period, month in RAW["months"].items():
        for measure, field in SAMPLE_FIELD.items():
            r = store.get_evidence(f"{RAW['trust_id']}:{period}:{measure}")
            assert r.reported_value == Decimal(month[field])
            assert r.filing_url == month["filing_url"]


def test_evidence_ids_are_unique_and_resolve_to_their_record():
    store = EvidenceStore.from_carmax_sample()
    records = served_records(store)
    keys = [evidence_id(r) for r in records]
    assert len(records) == len(RAW["months"]) * len(DEFINITIONS) == len(set(keys))
    assert all(store.get_evidence(k) is r for k, r in zip(keys, records))


# ---------- structured claim (model and rules output) ----------

def test_claim_measures_are_the_approved_ones_plus_delinquency():
    assert set(typing.get_args(ClaimMeasure)) == set(DEFINITIONS) | {"delinquency"}


def test_every_labeled_claim_fits_the_structured_claim():
    """The labeled set is graded field by field against StructuredClaim (README 5.7)."""
    for c in load():
        fields = c.model_dump(include={"trust", "measure", "kind", "period", "from_period",
                                       "to_period", "direction", "value", "unit"})
        if fields["measure"] not in typing.get_args(ClaimMeasure):
            fields["measure"] = None                       # not an approved measure
        StructuredClaim(**fields, source="rules")


VALID = dict(trust="CarMax 2019-1", measure="late_balance", kind="change", from_period="2022-06",
             to_period="2022-07", direction="down", value="415179.38", unit="USD", source="llm")


def test_valid_claim_keeps_the_value_as_an_exact_decimal():
    assert StructuredClaim(**VALID).value == Decimal("415179.38")


@pytest.mark.parametrize("change", [
    {"measure": "charge_offs"},                           # not an approved measure
    {"unit": "dollars"},                                  # unit outside the allowed list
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
                 value="1335", unit="count", source="rules")
    StructuredClaim(**level)
    for extra in ({"direction": "up"}, {"from_period": "2022-06"}):
        with pytest.raises(ValidationError):
            StructuredClaim(**{**level, **extra})


def test_quoted_words_must_appear_exactly_in_the_sentence():
    sentence = "The late balance fell by $415,179.38 in July."
    assert StructuredClaim(**VALID, quoted_words=["late balance", "fell"]).quotes_appear_in(sentence)
    assert not StructuredClaim(**VALID, quoted_words=["delinquent dollars"]).quotes_appear_in(sentence)
    assert not StructuredClaim(**VALID, quoted_words=[""]).quotes_appear_in(sentence)
