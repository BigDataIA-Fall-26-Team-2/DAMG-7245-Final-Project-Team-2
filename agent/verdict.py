"""Python decides the verdict (README 5.5, Diagram 7). The model never does.

The comparison itself is Dhruvi's validation.claims.grade, reused unchanged. grade() reads its
own built-in LEVELS, not our evidence records, so this wrapper first fetches every value the claim
needs from the evidence store and calls grade() only if each one equals the value grade() will use.
If any differs or is missing, the claim is insufficient evidence: a verdict never rests on a number
that is not in the evidence. Once grade() takes the levels as a parameter (asked on PR #31), the
check becomes passing the levels in.
"""
from validation import claims as answer_key
from validation.definitions import DEFINITIONS

from .evidence_store import EvidenceStore, evidence_id
from .schemas import ClaimVerdict, MemoContext, StructuredClaim

# Statuses whose reported value a claim may be checked against. "reported" is the filing's own
# value, labeled as such in the evidence panel; held, unmatched or missing values are never used.
USABLE = {"reconciled", "reported"}

# Units a claim about each measure may use, for a level and for a change. A share is a percent and
# changes by percentage points; "% change" on a share is left to grade(), which calls it ambiguous
# (relative change or points?).
UNITS = {"level": {"late_count": {"count"}, "late_balance": {"USD"}, "late_share": {"percent"}},
         "change": {"late_count": {"count"}, "late_balance": {"USD"}, "late_share": {"percent", "points"}}}


def _insufficient(reason, ids=()):
    return ClaimVerdict(verdict="insufficient_evidence", reason=reason, evidence_ids=list(ids))


def decide(claim: StructuredClaim, ctx: MemoContext, store: EvidenceStore) -> ClaimVerdict:
    if claim.measure is None:
        return _insufficient("The sentence does not use an approved measure.")
    if claim.trust != ctx.trust:
        return _insufficient(f"No evidence loaded for {claim.trust}.")
    if claim.kind == "level" and claim.value is None:
        return _insufficient("A level claim with no value has nothing to check.")
    if claim.kind == "change" and claim.direction is None and claim.value is None:
        return _insufficient("A change claim with no direction or size has nothing to check.")

    measures = list(DEFINITIONS) if claim.measure == "delinquency" else [claim.measure]
    periods = [claim.period] if claim.kind == "level" else [claim.from_period, claim.to_period]

    lines, ids = [], []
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
            lines.append(f"{m} {p}: {r.reported_value} {r.unit} (line {r.report_line}, {r.status})")

    allowed = UNITS[claim.kind].get(claim.measure)
    if allowed and claim.unit and claim.unit not in allowed:
        return ClaimVerdict(verdict="contradicted", evidence_ids=ids,
                            reason=f"A {claim.kind} of {claim.measure} is in {'/'.join(sorted(allowed))}, "
                                   f"not {claim.unit}. " + "; ".join(lines))

    verdict = answer_key.grade(claim.model_copy(update={"trust": answer_key.TRUST}))
    return ClaimVerdict(verdict=verdict, reason="; ".join(lines), evidence_ids=ids)
