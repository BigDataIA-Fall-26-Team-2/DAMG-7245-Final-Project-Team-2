# AI usage — Sai Gunavardhan

| Date | Tool and model | Task and AI contribution | Human verification or resulting artifact | Input tokens | Output tokens | Cost (USD) |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 2026-12-08 | Claude Code (Claude Opus 5.5) | Issue #12: rebuilt the loan XML-to-Parquet converter (exact decimals, repeated tags kept as lists, words such as "NONE" kept, batched writes), wrote an independent strict XML-vs-Parquet check and its tests, and a parallel download/convert/check runner; measured why the old conversion lost values. | 43 tests pass; strict check PASS for 599 of 599 months of the 12 trusts with 0 differences (1,582,844,760 values); all 599 SHA-256 equal the first download; reconciliation totals unchanged. Code in this PR for Lokesh to review. | unknown | unknown | unknown |
