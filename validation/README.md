# Validation and memo evaluation

Owner: Dhruvi. This package holds the written measure definitions, the independent checks of the production
evidence step, the CarMax report-only example and the labeled memo claims. It does not calculate the three numbers
itself: that happens in one place, `pipeline/evidence.py` (PR #32), and every record uses the shared format in
`contracts/evidence.py`.

| File | Purpose |
| --- | --- |
| `definitions.py` | The three measures in words, rules-v2: a loan is late if it is still in the pool (no zero-balance code) and more than 30 days past due, including loans owing $0. CarMax late loans owing less than $0 are held. Also names the CarMax report line and printed decimals for each measure. |
| `demo.py` and the CarMax sample | Builds shared `contracts.evidence` records for June-July 2022. All six are `reported` (the report's own numbers), so none is verified (`is_verified` is False). The share's recalculation from report lines 74e and 5, compared with line 74f by the production comparison, is kept as a labelled **diagnostic** (value, raw difference, match result), **not loan-verified**. Records are never saved to the evidence store. July also shows the loan file's own pool ($234,466,608.75, about 5.9790%) next to the report basis (5.9794%). Shows why "delinquency increased" is ambiguous. |
| `claims.py` and `samples/claim_set.json` | 60 labeled memo sentences, a 20-example development split and a 40-example held-out split. The answer-key check verifies fixture consistency. |
| `reviewer_test.py`, `REVIEWER_TEST.md` and `samples/reviewer_memos.json` | Reviewer test (README 5.7 row 15): two comparable memos with planted errors, reviewer sheets, the tool's output, and scoring of missed errors, false alarms and minutes per memo. |

`tests/test_validation.py` runs my independent matching cases against `pipeline.evidence.compare`. They cover
exact counts, cent and half-cent boundaries, the $2 whole-dollar allowance from $1,000 (and exact below it,
including 998.40 vs 998), the printed-percent precision, and Ally's sum of four rounded lines. Settled differences
from my first helper: half a cent is already a mismatch, a share exactly half a printed digit away is accepted, and
the raw nonzero difference is kept. My separate matcher has been removed. The same test file checks Lokesh's A/B/C
example (late count 2, balance $500) and that a CarMax late loan below $0 stays held.

A second reviewer should verify the claim labels against the filings before the held-out examples are used to
grade the agent.

```sh
python -m pip install pandas pyarrow "pydantic>=2" duckdb pytest
python -m pytest -q tests/
python -m validation.demo
python -m validation.claims
```
