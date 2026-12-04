# Notebook follow-up review — December 4

Reviewed checkout `e80034e`, including notebook fixes in `a8710eb`. This is a deterministic code/export review, not an independent rerun of SEC downloads or paid model calls. Guna remains the sole notebook owner.

## Fixed in the targeted probes

- Parenthesized and minus-prefixed amounts retain their negative sign.
- Replacement characters in amounts produce an unreadable result instead of a guessed number.
- A reported 999 amount no longer passes the whole-dollar rounding exception for a computed 1000.5.
- The cents-format mismatch and empty-period rejection regressions still pass.
- The declared pandas minimum is now 2.2 for `include_groups` support.
- Rejected model output is no longer displayed by the output branch (code inspection).

## Unresolved release blockers

1. **Missing inputs can pass ingestion clearance.** Probes with missing delinquency, partial missing dates and missing asset IDs still clear. Multiple exact reporting dates within a month also clear; define and test the required date granularity. Required-field coverage must gate affected checks, and nulls must not silently become valid zeros.
2. **The grounding verifier accepts unsupported claims.** It accepts 99% with only 1000 in evidence, 123 as a substring of 91234, a USD value presented as a percentage, unsupported `next_step` numbers, and an unsupported fraud claim. Validate every answer field against typed evidence/units and permit explicit hypotheses only with clear labels; abstain otherwise.
3. **Proposed execution limits are not enforced in this notebook.** Model/tool counts, wall-clock deadlines and cumulative token/cost limits need executable tests before a live assistant is connected.
4. **Source-version/definition handling is incomplete.** Amendment selection and definition versioning need documented rules and fixtures before generalized monthly publication.

These are not documentation-only changes. The new limitations table correctly discloses them but does not resolve them.

## Saved export assessment

- 13 real-labeled records, run `20261203T225418Z`, rule `poc-v1`: six Santander, six CarMax, one Ally `all` sentinel. This is not an 18-record evaluated metric set.
- All 12 numeric differences agree with computed minus reported using Decimal arithmetic.
- Santander: six reconciled; CarMax: three reconciled and three held; Ally: whole-month period mismatch, values absent.
- The snapshot predates the latest fixes. Arithmetic consistency does not prove source extraction correctness or constitute a fresh pipeline rerun.
- Evidence links are present; exact report-line excerpts and per-record source hashes are absent. Do not invent them in the UI.

**Decision:** suitable for an explicitly labeled, offline proposal walkthrough. Not cleared for automatic publication or live model answers. The preview displays original statuses, excludes held required inputs from derived calculations, and keeps reviewer notes separate from validation.

## Next handoff

Guna: fix input gating and regenerate the export with a new run ID after the agreed test cases pass. Shravya: strengthen grounding and enforce runtime limits for the final agent. Dhruvi: confirm null semantics, date granularity, metric dependencies and rounding policy. Sai: integrate accepted outputs while preserving hold states and provenance.
