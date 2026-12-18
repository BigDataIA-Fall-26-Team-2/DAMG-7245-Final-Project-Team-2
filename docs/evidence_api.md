# Evidence API for issue #14

The API serves the pipeline's shared `contracts.evidence.EvidenceRecord` from a published Parquet snapshot. It does not recalculate measures, change statuses, or use the old notebook fixture. The dashboard and memo routes adapt these records for the analyst workflow; see [frontend setup](../frontend/README.md) for authentication and report-preview configuration.

## Run locally (Python 3.12)

```bash
python -m pip install -r api/requirements-test.txt
python -m pytest -q tests/test_evidence_api.py
RTL_AUTH_MODE=local RTL_LANTERN_SNAPSHOT_DIR=data/curated/evidence python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

The directory must contain `evidence.parquet` and `evidence_months.parquet` from the same pipeline publication. With no environment setting, the default is `data/curated/evidence` relative to the repository root. Missing data stops startup; offline tests generate their own synthetic shared-contract Parquet files.

## Read from private S3

```bash
export RTL_LANTERN_SNAPSHOT_S3=s3://lantern-team2-dvc-fall-2026/final-project/curated/evidence/
unset RTL_LANTERN_SNAPSHOT_DIR
AWS_PROFILE=lantern AWS_DEFAULT_REGION=us-east-1 python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Use your configured AWS profile locally or an instance/task role when deployed. The role needs `s3:GetObject` for the two objects under that prefix (and KMS decryption permission if the bucket uses a customer-managed KMS key). Do not embed credentials in code or environment files committed to git. This API only reads S3; it does not publish artifacts or change bucket configuration.

Both files are loaded into memory once at startup. The adapter checks shared-schema validity, a single nonempty run ID across both files, one timezone-aware evidence check timestamp, matching trust-month coverage, unique evidence keys, and all three measures per month. Missing, denied, corrupt or inconsistent files fail startup without falling back to sample records. Configuring both S3 and a local directory is an error. Restart to load a new publication. A publication overwritten during startup can fail the consistency check; retry after publishing both files. The paired run check does not provide an atomic S3 transaction.

## Routes and shared response fields

Open `/docs` for Swagger UI or `/openapi.json` for the schema:

1. `GET /trusts` returns `cik`, name and available periods.
2. `GET /trusts/1762278/measures?period=2022-07` returns shared records for that trust-month.
3. `GET /evidence/1762278:2022-07:late_share` retrieves the same record by its shared identity.
4. `GET /health` reports the loaded snapshot ID and freshness.
5. `POST /memo/check` checks memo text claim by claim (#73); see [Memo claim check](#memo-claim-check).

All original record fields remain intact: `cik`, `report_month`, `measure`, `computed_value`, `reported_value`, definitions, formulas, versions, filing URLs, inputs, diagnostics, reasons and denominator metadata. Decimal numbers are serialized as strings. Measures remain `late_count`, `late_balance`, and `late_share`; the API does not introduce another share calculation. `denominator_basis`, `report_share_basis`, `denominator_source`, `denominator_amount`, `pool_check`, and `pool_difference` describe the pipeline's actual basis, including a held pool check.

The response adds `evidence_id` (`cik:report_month:measure`), `data_origin="lantern_parquet"`, and `is_verified`, derived directly from the shared record predicate. Only `reconciled` is verified; `reported`, `held`, `not_reconciled` and `no_comparable_evidence` are not. Report-only demo records remain reported even if report arithmetic matches. A held record may retain provisional values; they are never promoted by the API.

Freshness uses the pipeline's `checked_at`, **not an invented upload/publication time**. When the EDGAR watcher is enabled, its last clean check also counts and is returned as `sec_confirmed_at`: every trust answered and no filing on SEC is missing from the loaded evidence. A watcher time later than the server clock is ignored. More than 24 hours since the newer of the two checks is stale. `GET /filings/updates` returns the same status and time for the loaded snapshot, so an open dashboard updates its badge without reloading measures. It describes the loaded snapshot, not the age of the underlying collection month. IDs identify trust-month-measure and remain stable across runs; `snapshot_id`, `run_id` and `rules_version` identify the loaded revision.

This replaces the original unmerged fixture API contract: clients must migrate `trust_id` to `cik`, `period` to `report_month`, `calculated_value` to `computed_value`, and old share aliases to `late_share`. Old fixture IDs return 404. No legacy fixture records are mixed into production results.

## Memo claim check

`POST /memo/check` takes `{"text", "cik", "period"}`: the memo text, a trust and a default month. The Credit memo page sends the trust of the memo's attached figures and the latest month cited for it; a memo without figures sends the trust and month selected on the dashboard. It splits the text into sentences and runs `agent.check.check_claim` on each one against the loaded snapshot. Each claim returns `sentence`, `status` (`checked` or `clarify`), `verdict`, `reason`, `source` (`rules`, `llm` or `none`), `suggested_wording`, `clarifying_question`, `manual_review` and `evidence_ids`. The IDs are dashboard IDs (`snapshot_id:cik:month:measure`, with `late_share` as `late_share_report_basis_pct`), so `GET /dashboard/evidence/{id}` opens them. The response also has `snapshot_id`, `checked_at`, `context` (short trust name and month), `mode` and `not_checked`.

- **Advice only.** The check never reads or writes the memo store and cannot save, submit, approve or reject a memo.
- **One measure per sentence.** A sentence that names more than one measure (for example "the late loan count and the amount owed both fell") gets no verdict: it returns insufficient evidence for manual review and asks the writer to split it. Detection (`agent.check.named_measures`) uses the measure words of `agent/rules.py`, so the two stay in sync.
- **Roles.** Analysts and reviewers; viewers get 403. With Clerk configured, a signed-out request gets 401.
- **Rules only.** In local demo mode (`RTL_AUTH_MODE=local`, no Clerk settings) or without `ANTHROPIC_API_KEY`, the model is never called; sentences the rules cannot read come back as insufficient evidence for manual review (`mode: "rules_only"`).
- **Limits.** At most 5,000 characters and 30 sentences (422 beyond either). At most 3 sentences per check go to the model, each with the per-claim budget (3 calls, 8k input / 1k output tokens, 30 s); later ones are counted in `not_checked` and need manual review. One check runs at a time; another gets 429 with `Retry-After: 1`. Model calls are logged to `logs/model_calls.jsonl` without the memo text.

## Validation

API tests generate real Parquet and exercise both endpoints, all five statuses, full field preservation, held denominator checks, record-only provenance, filters, OpenAPI, freshness, invalid publications and startup errors. S3 tests use botocore Stubber with fake credentials: successful reads, body cleanup, missing objects and access denial require no AWS connection. Live bucket permissions and the deployed snapshot must be validated separately using the intended deployment role.
### Filing previews

Set `RTL_REPORT_CACHE_BUCKET=lantern-team2-dvc-fall-2026` on the API to fetch missing SEC HTML exhibits on demand. Set `RTL_SEC_USER_AGENT` to the team's declared SEC identity and monitored contact for deployed use. The cache stores individual exhibits under `final-project/report-preview-cache/`. The original XML and ZIP downloads are outside this cache.

The service account needs `s3:GetObject` and `s3:PutObject` for the cache prefix, and `s3:ListBucket` as needed for S3 to distinguish a missing key from denied access. A shared lock directory is required across API workers on the same host. With multiple containers on that host, mount the same `RTL_REPORT_LOCK_DIR` into each one. The lock is host-local, so independent hosts can fetch the same exhibit concurrently. Conditional S3 writes prevent duplicate stored objects. Preview requests have their own EDGAR limiter. Coordinate it with ingestion if both run from the same public IP.

Merge the rule in `deploy/report-preview-lifecycle-rule.json` into the bucket's existing lifecycle configuration using an administrative account. It expires HTML objects 90 days after their last upload or replacement. Reads do not extend retention. The API refreshes an exhibit it encounters after 90 days even if S3 has not removed it yet. For a versioned bucket, check noncurrent-version retention separately when confirming storage cleanup.

Protected routes default to Clerk authentication and reject requests when configuration is missing. The local command above explicitly opts into unauthenticated development on loopback. For deployment set `RTL_AUTH_MODE=clerk`, `CLERK_ISSUER` and `CLERK_AUTHORIZED_PARTIES`; never deploy in local mode.
