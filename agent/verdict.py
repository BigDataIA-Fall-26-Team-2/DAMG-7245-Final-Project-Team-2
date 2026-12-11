"""Python decides the verdict (README 5.5, Diagram 7). The model never does.

Every value a claim needs is fetched from the evidence store first. If any is missing, held, or
differs from the answer key's values, the claim is insufficient evidence: a verdict never rests on
a number that is not in the evidence.

A claim with no value (only a direction, or "delinquency") goes to Dhruvi's validation.claims.grade,
reused unchanged. A claim with a value is compared here, because grade() compares at a fixed 0, 2 or
4 decimals: a memo that writes "5.98%" for 5.9794% is right at the precision it uses, so the value
is compared at the decimals the sentence wrote (never finer than the filing's). This file also
handles bounds ("more than 1,300"), a level reached ("rose to 1,335") and a percent change of a
count or balance. Once grade() takes the levels as a parameter (asked on PR #31), the grader check
becomes passing the levels in.
"""
from decimal import ROUND_HALF_UP, Decimal

from validation import claims as answer_key
from validation.definitions import DEFINITIONS

from .evidence_store import EvidenceStore, evidence_id
from .schemas import ClaimVerdict, MemoContext, StructuredClaim

# Statuses whose reported value a claim may be checked against. "reported" is the filing's own
# value, labeled as such in the evidence panel; held, unmatched or missing values are never used.
USABLE = {"reconciled", "reported"}

# Units a claim about each measure may use, for a level and for a change. A share is a percent and
# changes by percentage points; "% change" on a share is ambiguous (relative change or points?).
# A count or balance may change by a percent: the relative change from from_period.
UNITS = {"level": {"late_count": {"count"}, "late_balance": {"USD"}, "late_share": {"percent"}},
         "change": {"late_count": {"count", "percent"}, "late_balance": {"USD", "percent"},
                    "late_share": {"percent", "points"}}}


def _insufficient(reason, ids=()):
    return ClaimVerdict(verdict="insufficient_evidence", reason=reason, evidence_ids=list(ids))


def _matches(actual: Decimal, said: Decimal, unit: str, bound: str | None) -> bool:
    """Exact comparison for a bound; otherwise equal when rounded to the decimals the sentence used,
    or to the answer key's decimals for the unit if the sentence used more."""
    if bound:
        return {"above": actual > said, "at_least": actual >= said,
                "below": actual < said, "at_most": actual <= said}[bound]
    q = Decimal(1).scaleb(max(said.as_tuple().exponent, -answer_key.PLACES[unit]))
    return actual.quantize(q, ROUND_HALF_UP) == said.quantize(q, ROUND_HALF_UP)


def decide(claim: StructuredClaim, ctx: MemoContext, store: EvidenceStore) -> ClaimVerdict:
    if claim.measure is None:
        return _insufficient("The sentence does not use an approved measure.")
    if claim.trust != ctx.trust:
        return _insufficient(f"No evidence loaded for {claim.trust}.")
    if claim.kind == "level" and claim.value is None:
        return _insufficient("A level claim with no value has nothing to check.")
    if claim.kind == "change" and claim.direction is None and claim.value is None:
        return _insufficient("A change claim with no direction or size has nothing to check.")
    periods = [claim.period] if claim.kind == "level" else [claim.from_period, claim.to_period]
    if not all(periods):
        return _insufficient("The claim does not say which months it covers.")

    measures = list(DEFINITIONS) if claim.measure == "delinquency" else [claim.measure]
    lines, ids, values = [], [], {}
    for m in measures:
        found = {r.period: r for r in store.get_measures(ctx.trust_id, m, periods)}
        for p in periods:
            r = found.get(p)
            if r is None:
                return _insufficient(f"No {m} evidence for {ctx.trust} in {p}.", ids)
            ids.append(evidence_id(r))
            if r.status not in USABLE:
                return _insufficient(f"{m} for {p} is {r.status}: {r.reason}", ids)
            if answer_key.LEVELS.get((m, p)) != r.reported_value:
                return _insufficient(f"{m} for {p} differs from the grader's values; not checked.", ids)
            values[p] = r.reported_value
            lines.append(f"{m} {p}: {r.reported_value} {r.unit} (line {r.report_line}, {r.status})")

    def done(verdict, note=""):
        return ClaimVerdict(verdict=verdict, evidence_ids=ids, reason=note + "; ".join(lines))

    as_level = claim.kind == "level" or claim.change_value == "new_level"
    allowed = UNITS["level" if as_level else "change"].get(claim.measure)
    if allowed and claim.unit and claim.unit not in allowed:
        return done("contradicted", f"A {'level' if as_level else 'change'} of {claim.measure} is in "
                                    f"{'/'.join(sorted(allowed))}, not {claim.unit}. ")

    if claim.value is None or claim.measure == "delinquency":
        return done(answer_key.grade(claim.model_copy(update={"trust": answer_key.TRUST})))

    m = claim.measure
    level_unit = answer_key.LEVEL_UNIT[m]
    if claim.kind == "level":
        ok = _matches(values[claim.period], claim.value, level_unit, claim.bound)
        return done("supported" if ok else "contradicted")

    diff = values[claim.to_period] - values[claim.from_period]
    direction = "up" if diff > 0 else "down" if diff < 0 else "flat"
    if claim.direction and claim.direction != direction:
        return done("contradicted", f"The {m} went {direction}, not {claim.direction}. ")
    if claim.change_value == "new_level":       # "rose to 1,335": direction above, then the level
        ok = _matches(values[claim.to_period], claim.value, level_unit, claim.bound)
    elif claim.unit == "percent" and m == "late_share":
        return done("ambiguous", "A % change in a share may be relative or in percentage points. ")
    elif claim.unit == "percent":
        if values[claim.from_period] == 0:
            return done("insufficient_evidence", "No percent change from zero. ")
        ok = _matches(abs(diff) / values[claim.from_period] * 100, claim.value, "percent", claim.bound)
    else:
        ok = _matches(abs(diff), claim.value, answer_key.CHANGE_UNIT[m], claim.bound)
    return done("supported" if ok else "contradicted")
