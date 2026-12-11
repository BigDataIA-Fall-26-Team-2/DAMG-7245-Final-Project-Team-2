"""Labeled claim set and its answer-key checker (README 5.7: "Labeled claim set").

Each memo sentence is labeled by hand with structured fields (trust, measure,
months, direction, value, unit) and the expected verdict. `grade` works the
verdict out again from the evidence, so a label that disagrees with the filing
numbers is caught before the set is used to grade the AI or the rules baseline.

Run from the repo root:  python -m validation.claims
"""
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Verdict = Literal["supported", "contradicted", "ambiguous", "insufficient_evidence"]
TRUST = "CarMax 2019-1"
SET_PATH = Path(__file__).parent / "samples" / "claim_set.json"

# Evidence for CarMax 2019-1 (certificate lines 5 and 74; loan-level movement from README 5.4)
LEVELS = {
    ("late_count", "2022-06"): Decimal(1331), ("late_count", "2022-07"): Decimal(1335),
    ("late_balance", "2022-06"): Decimal("14433950.26"), ("late_balance", "2022-07"): Decimal("14018770.88"),
    ("late_share", "2022-06"): Decimal("5.7598"), ("late_share", "2022-07"): Decimal("5.9794"),
    ("pool_balance", "2022-06"): Decimal("250598410.03"), ("pool_balance", "2022-07"): Decimal("234449903.54"),
    ("newly_late_count", "2022-07"): Decimal(376), ("cured_count", "2022-07"): Decimal(372),
    ("late_31_60_count", "2022-07"): Decimal(835), ("late_31_60_balance", "2022-07"): Decimal("8500588.72"),
}
LEVEL_UNIT = {"late_count": "count", "late_balance": "USD", "late_share": "percent", "pool_balance": "USD",
              "newly_late_count": "count", "cured_count": "count",
              "late_31_60_count": "count", "late_31_60_balance": "USD"}
CHANGE_UNIT = {**LEVEL_UNIT, "late_share": "points"}   # a share changes by percentage points
DELINQUENCY = ["late_count", "late_balance", "late_share"]  # what "delinquency" can mean
PLACES = {"count": 0, "USD": 2, "percent": 4, "points": 4}


class LabeledClaim(BaseModel):
    id: int
    text: str
    trust: str = TRUST
    measure: str | None              # None = no approved measure (forecast, advice, opinion)
    kind: Literal["level", "change"]
    period: str | None = None        # for a level claim
    from_period: str | None = None   # for a change claim
    to_period: str | None = None
    direction: Literal["up", "down", "flat"] | None = None
    value: Decimal | None = None     # level, or size of the change (always positive)
    unit: str | None = None
    expected: Verdict
    split: Literal["dev", "held_out"]
    note: str = ""


def _eq(a: Decimal, b: Decimal, unit: str) -> bool:
    q = Decimal(1).scaleb(-PLACES[unit])
    return a.quantize(q) == b.quantize(q)


def _move(m, c):
    d = LEVELS[(m, c.to_period)] - LEVELS[(m, c.from_period)]
    return d, ("up" if d > 0 else "down" if d < 0 else "flat")


def grade(c: LabeledClaim) -> Verdict:
    if c.trust != TRUST or c.measure is None:
        return "insufficient_evidence"

    if c.measure == "delinquency":                       # names no measure
        if any((m, p) not in LEVELS for m in DELINQUENCY for p in (c.from_period, c.to_period)):
            return "insufficient_evidence"
        moves = {_move(m, c)[1] for m in DELINQUENCY}
        if len(moves) > 1:
            return "ambiguous"
        return "supported" if c.direction in moves else "contradicted"

    if c.kind == "level":
        if (c.measure, c.period) not in LEVELS:
            return "insufficient_evidence"
        return "supported" if _eq(c.value, LEVELS[(c.measure, c.period)], LEVEL_UNIT[c.measure]) else "contradicted"

    if (c.measure, c.from_period) not in LEVELS or (c.measure, c.to_period) not in LEVELS:
        return "insufficient_evidence"
    if c.value is not None and c.unit == "percent" and c.measure == "late_share":
        return "ambiguous"                               # "% change": relative change or points?
    diff, direction = _move(c.measure, c)
    if c.direction and c.direction != direction:
        return "contradicted"
    if c.value is not None and not _eq(c.value, abs(diff), CHANGE_UNIT[c.measure]):
        return "contradicted"
    return "supported"


def load(path: Path = SET_PATH) -> list[LabeledClaim]:
    return [LabeledClaim(**r) for r in json.loads(path.read_text())]


def main():
    claims = load()
    disagree = [c for c in claims if grade(c) != c.expected]
    print(f"\nLabeled claim set: {len(claims)} sentences")
    print("  By verdict:", dict(Counter(c.expected for c in claims)))
    print("  By split:  ", dict(Counter(c.split for c in claims)))
    print(f"  Answer-key check: {len(claims) - len(disagree)}/{len(claims)} labels agree with the evidence")
    for c in disagree:
        print(f"    #{c.id} labeled {c.expected}, evidence says {grade(c)}: {c.text}")
    print("\nExamples:")
    for i in (5, 22, 27, 37, 43, 49):
        c = next(x for x in claims if x.id == i)
        print(f"  [{c.expected:21}] {c.text}")
    print()


if __name__ == "__main__":
    main()
