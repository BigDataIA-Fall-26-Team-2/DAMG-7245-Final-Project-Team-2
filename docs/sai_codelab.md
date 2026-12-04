# Sai Lokesh's Codelab contribution: analyst application and deployment plan

**Owner:** Sai Lokesh · **Audience:** team members and graders · **Estimated walkthrough:** 10 minutes

This is one contribution to the team Codelab, not the complete project Codelab. Shravya assembles the final Codelab with Guna's data/notebook section and Dhruvi's validation section.

## 1. What you will demonstrate

Run a static analyst application against the committed notebook export. Inspect reconciled and held cases, follow source evidence, ask supported demonstration questions, and export an analyst note. Then distinguish this working prototype from the planned cloud deployment.

The analyst's task is to decide which reported metrics can be used and which require investigation. A discrepancy is a reason to inspect the evidence; it does not prove fraud.

## 2. Prerequisites and startup

You need Python 3, a browser, and this repository. This section does not require notebook packages, AWS credentials, Docker, npm, or an LLM API key.

From the repository root:

```sh
python3 scripts/serve_proposal_demo.py
```

Expected terminal output includes:

```text
Built proposal-demo.html from 13 saved records
Notebook-data demo: http://localhost:8000
```

Open <http://localhost:8000> and enter:

| Field | Value |
| --- | --- |
| Username | `Analyst` |
| Password | `analyst` |

Credentials are case-sensitive. This is a client-side demonstration login, not secure authentication. Public saved data is embedded in the page; login does not protect it.

If port 8000 is occupied, run `python3 scripts/serve_proposal_demo.py --port 8001` and open <http://localhost:8001>. Stop the server with Ctrl+C. Restart after changes: the server loads the generated page at startup. Alternatively, open `mockup/proposal-demo.html` directly in a browser.

## 3. Understand the data connection

```mermaid
flowchart LR
    N["Guna's notebook"] --> J["Saved check_records.json"]
    J --> B["Python page builder"]
    T["HTML / CSS / JavaScript template"] --> B
    B --> H["Self-contained demo HTML"]
    H --> S["Local Python HTTP server"]
    S --> U["Browser analyst workspace"]
    U --> E["User opens original SEC filing link"]
```

The notebook is not rerun when the app starts. The builder reads `notebooks/outputs/check_records.json`, checks record uniqueness and stored arithmetic, and embeds the records with a source SHA-256 digest. It does not independently validate SEC extraction or repair notebook limitations.

The saved run is `20261203T225418Z`, with definition version `poc-v1`. It contains **13 records**: six Santander metric checks, six CarMax metric checks, and one Ally whole-month hold. It is not 18 completed metric checks. The saved run predates the latest notebook fixes.

## 4. Explore the dashboard

After signing in, inspect the dashboard:

| Expected display | Value | Interpretation |
| --- | ---: | --- |
| Trust cases | 3 | Three selected historical cases |
| Reconciled metrics | 9 | Nine of twelve evaluated metric records |
| Held metrics | 3 | Three CarMax comparisons require investigation |
| Whole-month holds | 1 | Ally's metrics were not evaluated |

The trust watchlist shows reporting month, verification status and rate eligibility. Verification coverage is a count of stored passed checks, not a measure of credit quality. These different reporting months are not a contemporaneous portfolio comparison. No historical trend is fabricated from these single-month examples.

## 5. Inspect the three cases

### Santander: a reconciled case

1. Click **View checks** for Santander Drive 2019-1.
2. Confirm reporting month **2019-11** and six reconciled metric records.
3. Inspect ending balance: computed and reported values both equal **$798,830,555.43**.
4. Confirm the displayed **3.46%** delinquent balance rate.

The calculation is:

```text
(61–90 day balance + 91–120 day balance) / ending balance × 100
= (19,073,476.17 + 8,574,092.65) / 798,830,555.43 × 100
≈ 3.46%
```

This is specifically a **61–120 day delinquent balance rate**, not a count of borrowers or a 61+ day rate. Its three required inputs must have reconciled stored statuses. The UI uses integer cents for this calculation. Passing these comparisons does not prove the pool is risk-free or that every upstream safeguard passed.

### CarMax: a metric mismatch

1. Select **CarMax Auto Owner 2019-1 · 2022-07**.
2. Inspect ending balance:

| Field | USD |
| --- | ---: |
| Computed | 234,466,608.75 |
| Reported | 234,449,903.54 |
| Computed minus reported | 16,705.21 |

3. Confirm ending balance, beginning balance and charged-off amount are held.
4. Confirm the delinquency rate says **Withheld**. Although its two delinquency inputs reconcile, ending balance is also required.
5. Open **Lender report** or **Loan-level file** in the evidence panel. These are original SEC links; external access is required. Exact report-line excerpts are not included in this export.

The reason shown is the saved comparison outcome. Do not describe the mismatch as proof of fraud or a confirmed definition difference.

### Ally: a whole-month hold

1. Select **Ally Auto Receivables 2019-1 · 2019-02**.
2. Confirm a single **Whole-month hold** with `PERIOD_MISMATCH`.
3. Read the recorded reason: the loan file's period is **12-31-2018**, rather than the requested **2019-02**.
4. Confirm values are **Not evaluated**, and the rate is **Withheld**.

This sentinel is intentionally not expanded into six apparently completed checks.

## 6. Try the assistant and review flow

1. Open **Assistant** and choose **Explain the status**.
2. Try **Explain the rate** and **Source evidence**.
3. Ask an unsupported question, such as “Predict the bond price.” The assistant should explain that it cannot answer from the saved checks.
4. Open **Reviews**, enter an observation and click **Save session note**.
5. Export the notes. Confirm the downloaded JSON includes the trust, period, run ID and `demo_only` marker.
6. Return to Verification and confirm the original status has not changed.

Assistant responses are scripted from saved records, not model-generated. Notes exist only in page memory and clear on reload; export before leaving. The dashboard's **Export check records** downloads the original records separately. **About demo** contains provenance and known limitations.

## 7. Planned final architecture — not deployed by this demo

```mermaid
flowchart TB
    SEC["SEC filings"] --> Batch["Bounded Python batch pipeline"]
    Timer["Option A: systemd timer / explicit backfill command"] --> Batch
    Batch --> S3["Private S3: raw, Parquet, evidence, reviews"]
    S3 --> SQL["Athena + Glue catalog"]
    SQL --> API["FastAPI on EC2"]
    API --> UI["React static build / HTTPS reverse proxy"]
    API --> Agent["Bounded agent + embedded retrieval"]
    Agent --> Model["Allowlisted model API"]
    API --> Ledger["SQLite usage ledger on EBS"]
    API --> S3
    GH["GitHub Actions"] --> Hub["Docker Hub images"]
    Hub --> Host["EC2 Docker Compose deployment"]
    Host --> API
    Host --> CW["CloudWatch logs / alarms + SNS"]
```

| Component | Purpose | Sai's responsibility |
| --- | --- | --- |
| React / FastAPI | Analyst UI and application endpoints | Integrate accepted data and agent outputs; preserve holds and error states |
| EC2 / EBS / reverse proxy | Run containers, local state and HTTPS | Provision, configure access, measure capacity, deploy and roll back |
| S3 | Source/processed/evidence/review storage | Bucket policies, lifecycle and access integration |
| Athena / Glue catalog | Analytical SQL over processed data | Provision query access; Dhruvi owns analytical rules/schema definitions |
| Docker / Docker Hub | Reproducible application images | Build, scoped registry credentials, versioned images and digest deployment |
| GitHub Actions / IAM OIDC | Tests and deployment automation | CI/CD and scoped AWS access; Docker Hub requires separate credentials |
| CloudWatch / SNS / Budgets | Operational and spending visibility | Logs, alerts, resource inventory and teardown |
| SQLite usage ledger | Atomic single-host model quota tracking | Coordinate implementation with Shravya; verify restart persistence |

Guna owns the notebook and data-processing code. Dhruvi owns validation rules and analytical definitions. Shravya owns the agent/retrieval implementation and Codelab assembly. Sai integrates the application and owns infrastructure.

**Airflow is conditional option B:** review the actual DAG and prove interval/backfill selection, retries, idempotency and resource limits before choosing its additional host. Do not run two schedulers for the same work. See [deployment decision](deployment_decision.md). Enterprise replicas, managed databases, distributed queues and HA orchestration are separate expansion work. ECR, ElastiCache, Kubernetes and DVC are not prerequisites for this course demo.

## 8. Explain the cost model accurately

The local static demo makes **zero model calls and provisions no AWS resources**. It uses the user's existing computer.

The planned AWS budget is for **one shared deployment over 14 days / 336 hours**, not a fee per user or a fee charged again on every pipeline run. README §10 contains the itemized assumptions:

| Documented scenario | AWS subtotal | Status |
| --- | ---: | --- |
| Option A: one t3.medium application/batch host | $20.28 | Planning estimate; capacity/usage not measured |
| Option B: application host plus dedicated Airflow/batch host | $51.54 | Conditional estimate; DAG/resource acceptance required |

These figures reproduce the repository's existing cost model; this Codelab does not independently refresh list prices. Important assumptions include 105 billable GB of S3 storage, 0.25 billed TB of Athena scans, bounded logs/requests, and removal of retained resources at the end. Extra scans, runtime, retained storage and uncovered external-service charges change the total. Budget alerts do not stop spending.

**AI cost requires a separate confirmed model/rate.** The README's model name and per-token prices must be verified against the actual provider/model used before presenting its $5.60 allowance or combined totals as an approved budget. The intended envelope is 30,000 cumulative input and 4,000 output tokens per investigation:

```text
Per-investigation token estimate
= (30,000 × confirmed input price per million
 + 4,000 × confirmed output price per million) / 1,000,000

Maximum reference volume = 4 users × 20 investigations/day × 14 days = 1,120
```

Proposed safeguards are six model calls and six tool calls maximum including retries, timeouts, per-user/global quotas and a persistent usage ledger. These limits are planned, not demonstrated by the static app or enforced by the current notebook. Record actual billed usage separately from estimates.

## 9. Completion checks and handoff

- [ ] Log in and inspect all three cases.
- [ ] Show Santander's eligible rate and CarMax/Ally withholding.
- [ ] Open a source link and explain the limits of stored evidence.
- [ ] Demonstrate the assistant's supported response and unsupported-question fallback.
- [ ] Save/export a note without changing validation status.
- [ ] Explain local prototype versus planned cloud implementation.
- [ ] Confirm architecture choice and provider/model pricing before the final presentation.

The UI was browser-tested for login success/rejection/logout, navigation, all three cases, rate gating, evidence links, scripted fallback, escaped notes/export and mobile layouts. This is not a full notebook or cloud acceptance test. See [notebook review](notebook_review_2026_12_04.md) for remaining data/agent blockers.

**Handoff to Shravya:** include this contribution as the application/deployment module of the assembled Codelab. Use the current demo for screenshots. Keep the notebook, validation, agent and application sections clearly attributed. Link the assembled Codelab and ≤10-minute video from README when ready; this module alone does not complete the submission.
