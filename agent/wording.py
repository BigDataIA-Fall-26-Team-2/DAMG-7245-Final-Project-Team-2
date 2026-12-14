"""Suggested wording from fixed templates (README 5.5): the model never writes these numbers.

Every number comes from a verified evidence record and is formatted here:
  ambiguous "delinquency"  what each of the three measures did, e.g. "From June 2022 to July 2022,
                           4 more loans were over 30 days late (1,331 to 1,335), but their balance
                           fell by $415,179.38 (from $14,433,950.26 to $14,018,770.88), and the late
                           share rose by 0.2196 percentage points (from 5.7598% to 5.9794%)."
  contradicted             the measured fact, e.g. "The late balance fell from $14,433,950.26 in June
                           2022 to $14,018,770.88 in July 2022."
Supported claims need no rewrite; insufficient ones go to manual review. If any number needed is
missing or not verified, no wording is suggested.
"""
from datetime import date
from decimal import Decimal

from contracts.evidence import UNITS

from .evidence_store import MEASURES, EvidenceStore
from .schemas import ClaimVerdict, StructuredClaim

SUBJECT = {"late_count": "The number of loans more than 30 days late", "late_balance": "The late balance",
           "late_share": "The late share"}


def fmt(value: Decimal, unit: str) -> str:
    if unit == "loans":
        return f"{int(value):,}"
    if unit == "USD":
        return f"${value:,.2f}"
    return f"{value:.4f}%"                         # percent, at the certificate's 4 decimals


def month(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{date(y, m, 1):%B %Y}"


def _verified(store: EvidenceStore, cik: str, measure: str, periods: list[str]) -> dict[str, Decimal] | None:
    found = {r.report_month: r for r in store.get_measures(cik, measure, periods)}
    if any(p not in found or not found[p].is_verified for p in periods):
        return None
    return {p: found[p].reported_value for p in periods}


def _move(a: Decimal, b: Decimal) -> str:
    return "rose" if b > a else "fell" if b < a else "did not change"


def _delinquency(store, cik, frm, to) -> str | None:
    v = {m: _verified(store, cik, m, [frm, to]) for m in MEASURES}
    if any(x is None for x in v.values()):
        return None
    (c0, c1), (b0, b1), (s0, s1) = ((v[m][frm], v[m][to]) for m in ("late_count", "late_balance", "late_share"))
    dc = c1 - c0
    count = (f"the number of loans over 30 days late did not change ({fmt(c1, 'loans')})" if dc == 0 else
             f"{fmt(abs(dc), 'loans')} {'more' if dc > 0 else 'fewer'} loans were over 30 days late "
             f"({fmt(c0, 'loans')} to {fmt(c1, 'loans')})")
    balance = (f"their balance {_move(b0, b1)}" +
               ("" if b0 == b1 else f" by {fmt(abs(b1 - b0), 'USD')}") +
               f" (from {fmt(b0, 'USD')} to {fmt(b1, 'USD')})")
    share = (f"the late share {_move(s0, s1)}" +
             ("" if s0 == s1 else f" by {abs(s1 - s0):.4f} percentage points") +
             f" (from {fmt(s0, 'percent')} to {fmt(s1, 'percent')})")
    joint = "but" if _move(c0, c1) != _move(b0, b1) else "and"
    return f"From {month(frm)} to {month(to)}, {count}, {joint} {balance}, and {share}."


def _fact(store, cik, claim: StructuredClaim) -> str | None:
    m, unit = claim.measure, UNITS.get(claim.measure)
    if claim.kind == "level":
        v = _verified(store, cik, m, [claim.period])
        return v and f"{SUBJECT[m]} was {fmt(v[claim.period], unit)} in {month(claim.period)}."
    v = _verified(store, cik, m, [claim.from_period, claim.to_period])
    if v is None:
        return None
    a, b = v[claim.from_period], v[claim.to_period]
    return (f"{SUBJECT[m]} {_move(a, b)} from {fmt(a, unit)} in {month(claim.from_period)} "
            f"to {fmt(b, unit)} in {month(claim.to_period)}.")


def suggest(claim: StructuredClaim | None, verdict: ClaimVerdict, store: EvidenceStore) -> str | None:
    if claim is None or claim.measure is None:
        return None
    cik = claim.cik or store.find_cik(claim.trust)
    if cik is None:
        return None
    if verdict.verdict == "ambiguous" and claim.measure == "delinquency" and claim.kind == "change":
        return _delinquency(store, cik, claim.from_period, claim.to_period)
    if verdict.verdict == "contradicted" and claim.measure in MEASURES:
        return _fact(store, cik, claim)
    return None
