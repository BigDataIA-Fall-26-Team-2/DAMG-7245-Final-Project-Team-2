# AI usage — Shravya Ushake

| Date | Tool and model | Task and AI contribution | Human verification or resulting artifact | Input tokens | Output tokens | Cost (USD) |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 2026-12-11 | Claude Code (CLI), Claude Opus 5.5 | #15 Ask the Data: AI explored main (contracts/evidence.py, pipeline outputs, notebook guard), planned and drafted agent/sql_store.py (3 approved read-only DuckDB views), agent/sql_guard.py (sqlglot guard), agent/ask.py (question -> SQL -> guard -> rows, one repair, 10k/1k budget), agent/evaluate_ask.py and 87 FakeModel tests; copied the shared model_client.py unchanged from #16 | I approved the plan, the views (value = reported_value) and LIMIT 100; parser behavior probed with sqlglot 30.40 and DuckDB 2.0.1 before writing the guard; 192 tests pass with and without the anthropic package; the 10 dev questions and reference SQL are placeholders I will write; no live model call made | unknown | unknown | unknown |
