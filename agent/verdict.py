"""Python decides the verdict (README 5.5, Diagram 7). The model never does.

Every value a claim needs is fetched from the evidence store, by the claim's trust CIK, month and
measure. Only a verified record (contracts.evidence.EvidenceRecord.is_verified: status reconciled)
can support or contradict a claim, and the claim is compared with its reported_value (the filing's
number, which our loan-file number matched). Any other record makes the claim insufficient evidence:
  reported   the filing's own number, not recomputed from the loan file: shown, labelled as such
  held, not_reconciled, no_comparable_evidence: never used as support; the value is not cited
A missing month is insufficient evidence too, never zero.

Values are compared at the decimals the sentence wrote ("5.98%" for 5.9794% is right at that
precision), never finer than PLACES: 0 for loans, 2 for USD, 4 for percent and points (the CarMax
certificate's printed decimals). Bounds ("more than 1,300"), a level reached ("rose to 1,335") and a
percent change of a count or balance are handled here too.
"""
from decimal import ROUND_HALF_UP, Decimal

from contracts.evidence import UNITS

from .evidence_store import MEASURES, EvidenceStore, evidence_id
from .schemas import ClaimVerdict, MemoContext, StructuredClaim

PLACES = {"loans": 0, "USD": 2, "percent": 4, "points": 4}
CHANGE_UNIT = {**UNITS, "late_share": "points"}          # a share changes by percentage points

# Units a claim about each measure may use, for a level and for a change. "% change" on a share is
# ambiguous (relative change or points?); a count or balance may change by a relative percent.
ALLOWED_UNITS = {"level": {m: {u} for m, u in UNITS.items()},
                 "change": {"late_count": {"loans", "percent"}, "late_balance": {"USD", "percent"},
                            "late_share": {"percent", "points"}}}


def _insufficient(reason, ids=()):
    return ClaimVerdict(verdict="insufficient_evidence", reason=reason, evidence_ids=list(ids))


def _fmt(v: Decimal) -> str:
    """A stored decimal (8 places in Parquet) without trailing zeros: 1335, 14018770.88, 5.9794."""
    return str(v.quantize(Decimal(1))) if v == v.to_integral_value() else str(v.normalize())


def _direction(before: Decimal, after: Decimal) -> str:
    return "up" if after > before else "down" if after < before else "flat"


def _matches(actual: Decimal, said: Decimal, unit: str, bound: str | None) -> bool:
    """Exact comparison for a bound; otherwise equal when rounded to the decimals the sentence used,
    or to PLACES for the unit if the sentence used more."""
    if bound:
        return {"above": actual > said, "at_least": actual >= said,
                "below": actual < said, "at_most": actual <= said}[bound]
    q = Decimal(1).scaleb(max(said.as_tuple().exponent, -PLACES[unit]))
    return actual.quantize(q, ROUND_HALF_UP) == said.quantize(q, ROUND_HALF_UP)


def decide(claim: StructuredClaim, ctx: MemoContext, store: EvidenceStore) -> ClaimVerdict:
    if claim.measure is None:
        return _insufficient("The sentence does not use an approved measure.")
    cik = claim.cik or store.find_cik(claim.trust)
    if cik is None:
        return _insufficient(f"No evidence loaded for {claim.trust}.")
    if claim.kind == "level" and claim.value is None:
        return _insufficient("A level claim with no value has nothing to check.")
    if claim.kind == "change" and claim.direction is None and claim.value is None:
        return _insufficient("A change claim with no direction or size has nothing to check.")
    if claim.kind == "level" and claim.measure == "delinquency":
        return _insufficient("A level needs one measure; 'delinquency' names none.")
    periods = [claim.period] if claim.kind == "level" else [claim.from_period, claim.to_period]
    if not all(periods):
        return _insufficient("The claim does not say which months it covers.")

    trust = store.trusts().get(cik, claim.trust)
    measures = list(MEASURES) if claim.measure == "delinquency" else [claim.measure]
    lines, ids, values = [], [], {}
    for m in measures:
        found = {r.report_month: r for r in store.get_measures(cik, m, periods)}
        for p in periods:
            r = found.get(p)
            if r is None:
                return _insufficient(f"No {m} evidence for {trust} in {p}.", ids)
            ids.append(evidence_id(r))
            if not r.is_verified:
                if r.status == "reported" and r.reported_value is not None:
                    return _insufficient(
                        f"{m} {p}: {_fmt(r.reported_value)} {r.unit} is the filing's own number (line "
                        f"{r.report_line}), not verified against the loan file; not used for a verdict.", ids)
                return _insufficient(f"{m} for {p} is {r.status} ({r.reason_code}): {r.reason}. "
                                     "Not used for a verdict.", ids)
            values[(m, p)] = r.reported_value
            lines.append(f"{m} {p}: {_fmt(r.reported_value)} {r.unit} (line {r.report_line}, {r.status})")

    def done(verdict, note=""):
        return ClaimVerdict(verdict=verdict, evidence_ids=ids, reason=note + "; ".join(lines))

    as_level = claim.kind == "level" or claim.change_value == "new_level"
    allowed = ALLOWED_UNITS["level" if as_level else "change"].get(claim.measure)
    if allowed and claim.unit and claim.unit not in allowed:
        return done("contradicted", f"A {'level' if as_level else 'change'} of {claim.measure} is in "
                                    f"{'/'.join(sorted(allowed))}, not {claim.unit}. ")

    if claim.measure == "delinquency":              # names no measure: all three must move the same way
        moves = {_direction(values[(m, claim.from_period)], values[(m, claim.to_period)]) for m in measures}
        if claim.negated:                           # "delinquency did not rise": true only if none rose
            if claim.direction not in moves:
                return done("supported")
            if moves == {claim.direction}:
                return done("contradicted", f"All three late-loan measures went {claim.direction}. ")
            return done("ambiguous", "The three late-loan measures moved in different directions. ")
        if len(moves) > 1:
            return done("ambiguous", "The three late-loan measures moved in different directions. ")
        return done("supported" if claim.direction in moves else "contradicted")

    m = claim.measure
    if claim.kind == "level":
        ok = _matches(values[(m, claim.period)], claim.value, UNITS[m], claim.bound)
        return done("supported" if ok else "contradicted")

    before, after = values[(m, claim.from_period)], values[(m, claim.to_period)]
    diff, direction = after - before, _direction(before, after)
    if claim.negated:                               # "did not increase": any direction but that one
        if direction == claim.direction:
            return done("contradicted", f"The {m} went {direction}. ")
        return done("supported", f"The {m} went {direction}, not {claim.direction}. ")
    if claim.direction and claim.direction != direction:
        return done("contradicted", f"The {m} went {direction}, not {claim.direction}. ")
    if claim.value is None:
        return done("supported")
    if claim.change_value == "new_level":           # "rose to 1,335": direction above, then the level
        ok = _matches(after, claim.value, UNITS[m], claim.bound)
    elif claim.unit == "percent" and m == "late_share":
        return done("ambiguous", "A % change in a share may be relative or in percentage points. ")
    elif claim.unit == "percent":
        if before == 0:
            return done("insufficient_evidence", "No percent change from zero. ")
        ok = _matches(abs(diff) / before * 100, claim.value, "percent", claim.bound)
    else:
        ok = _matches(abs(diff), claim.value, CHANGE_UNIT[m], claim.bound)
    return done("supported" if ok else "contradicted")
