# Evidence API for issue #14

Run locally from the repository root with Python 3.11 or later.

```bash
python -m pip install -r api/requirements-test.txt
python -m pytest -q
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs) for the interactive API reference, including request parameters, response schemas, and errors. The machine-readable contract is available at [OpenAPI JSON](http://127.0.0.1:8000/openapi.json).

For a quick walkthrough, run `GET /trusts`, request measures for trust `1762278` and period `2022-07`, then copy an `evidence_id` into `GET /evidence/{evidence_id}`.

The [CarMax memo notebook](../notebooks/memo_review_demo.ipynb) supplies the fixture values and filing identities. Fixture agreement and API tests establish what the API returns. Source validation requires checking the original SEC XML against Parquet and comparing comparable measures with the servicer report. The fixture derives the percentage using the loan-file pool balance. PR #32 describes a percentage using the reported pool balance, so the production adapter must preserve the definition and denominator it actually uses. Snapshot freshness has no publication timestamp. A future pipeline publication timestamp supports a 24-hour freshness check. The test client exercises the dashboard's selection and evidence lookup paths without a live SEC or AWS request. Cross-trust comparison and the production adapter depend on the shared dataset from #10 and #13.


## Late-balance shares

Both calculations use the loan-file late balance and expose the denominator in the list and detail responses. For July 2022, the loan-file share (`late_share_pct`) uses $234,466,608.75 and returns 5.9790% with `unverified_inputs`. The report-basis share (`late_share_report_basis_pct`) uses $234,449,903.54 from line 5 and reproduces the published 5.9794%. Its `reconciled` status applies to the rate on that basis. The denominator's reconciliation status still records the pool balance mismatch.

These calculations use saved CarMax fixture inputs. The denominator source and linked pool balance evidence distinguish the two inputs.
