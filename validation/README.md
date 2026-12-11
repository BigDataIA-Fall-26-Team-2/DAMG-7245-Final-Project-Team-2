# validation (M1: shared contracts)

Owner: Dhruvi. Implements README §5.4 measures, the validation spec matching rules and the evidence record every component uses.

| File | What it is |
| --- | --- |
| `definitions.py` | The three measures: late count, late balance, late share (unit, 30-day threshold, numerator, denominator, report line) |
| `evidence.py` | `EvidenceRecord` (Pydantic): the shared format for API, agent and UI |
| `matching.py` | Matching rule: counts exact, money to the cent (or $2 for whole-dollar lines ≥ $1,000), shares at printed precision |
| `measures.sql` / `measures.py` | Measure SQL (DuckDB now, Athena later) plus hold rules: empty file, duplicate IDs, missing balance, owing loan missing days late |
| `samples/carmax_2019_1_jun_jul_2022.json` | Hand-recorded CarMax certificate values, lines 5 and 74 |
| `demo.py` | Prints the CarMax evidence records and checks "delinquency increased in July" |

```bash
pip install duckdb pydantic pytest
python -m validation.demo
pytest -q tests/test_validation.py
```

Not yet done: running `measures.sql` on the real CarMax Parquet (needs Guna's converted files), Athena run, second trust.
