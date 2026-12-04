# Read the Loans — Workplan

**Planning draft · December 2, 2026**
Proposal: December 4, 4:00 p.m. ET · Code freeze: December 15 · Final delivery: December 18.

This plan separates proposal work, final implementation, and optional stretch. Task statuses below are planned assignments, not verified completion claims. Update status and evidence links as work is completed.

## 0. Next steps by person (updated December 3, evening)

**Where we are:** the README is complete. The proof-of-concept notebook (`notebooks/proof_of_concept.ipynb`) is on `main` with real outputs: three real cases (Santander match, CarMax mismatch, Ally wrong month) through find, parse, audit, calculate, compare, infer, export and explain. Section 8, the LiteLLM agent, is on `main` with a live Claude Haiku 5.5 run that passed the grounding check. Lokesh's six review comments are addressed (audits now block, stricter rounding rule, 61–120 label, tracked check records).

### Dhruvi: P6 validation spec, P7 evaluation and KPIs (due Dec 3)

**To do**
1. Write the validation spec as a separate document (`docs/validation_spec.md`). For each of the six metrics in notebook section 4 (beginning and ending pool balance; 31–60, 61–90, 91–120 days late; charged off) give: definition, unit, which loans count, the named report line per lender, tolerance, and status rule.
2. Confirm or change the per-metric rule in README §5.4: a wrong month holds everything; a charge-off mismatch does not hold a matching balance; a derived metric (late %) needs all of its inputs reconciled.
3. Expected-outcome table for tests:
   - the three real cases, with the exact statuses the notebook produces (Santander: 6 reconciled; CarMax: 3 delinquency reconciled, both balances and charge-offs held; Ally: held for wrong month);
   - synthetic cases: missing value, duplicate loan ID, report line not found, owing loan with days-late missing.
4. P7: KPIs with denominators, e.g. months reconciled per lender (prototype: 497 of 599), pass rate per metric, agent grounding pass rate on a frozen question set, cost per answer.

**Better approaches to consider**
- Write the checks as SQL that runs unchanged in DuckDB (laptop and tests) and in the cloud query engine. Tests then run locally in seconds without AWS.
- Open question for CarMax (82 of its 147 months held on ending balance): CarMax's Exhibit 103, Item 3(f)(15) "Other Principal Adjustment", ties balances to charged-off principal. Test whether the monthly gap equals the balance of loans charged off that month. If it does, the rule becomes a documented lender-specific definition instead of an unexplained mismatch.

### Shravya: P8 agent design and response fixture (Dec 3), P9 Codelab (Dec 4 midday)

**To do**
1. P8 agent design. A working prototype is in notebook section 8 on `main`:
   - three read-only tools: `get_trust_metrics`, `get_check_evidence`, `get_field_definition` (search over the lender's Exhibit 103);
   - at most 6 tool calls; model called through LiteLLM, so the user chooses Claude, OpenAI or Gemini and enters their own key;
   - fixed answer fields: observation, evidence IDs, possible explanation, missing information, next step, answer status;
   - code-side checks: evidence must be gathered, every number must appear in tool results, every evidence ID must be real.
   - Live run on Claude Haiku 5.5 (4 tool calls, about $0.003): grounding check passed; it cited CarMax Exhibit 103 Item 3(f)(15) and linked the three held numbers. Use this output as the response fixture, labeled as live.
2. Lessons for the design, from three earlier live runs: (a) the model answered without calling tools, so it is now nudged once and an answer with no evidence is rejected; (b) it spent its tool budget on metrics, so the budget is 6 calls and the prompt saves calls for field definitions; (c) it computed a difference itself (781,036.60 − 579,276.90) and the number check rejected it, so the tools now return every difference and the model only copies numbers.
3. Confirm whether the brief requires embeddings or vector search, and record the answer in the change log (§7).
4. P9 Codelab: outline now; each person sends their own part. Guna's part (data and proof of concept) is drafted.

**Better approaches to consider**
- Exhibit 103 is small (about 40 definitions per trust). Keyword search works; if embeddings are required, embed only these passages and keep them in memory. No vector database is needed.
- Build the 20-case evaluation set from real held months plus questions the agent should refuse or answer "insufficient evidence".

### Sai Lokesh: P1–P3 README, UI and architecture; P11 submission (Dec 4)

**To do**
1. Review the README; add the Codelab and video links when ready.
2. UI/mockup: use the notebook's exported records (13 real check records in the §2 contract format) in a separate, clearly labeled real-output proposal preview. They are committed at `notebooks/outputs/check_records.json`.
3. Coordinate the submission audit by Dec 4, 3:00 p.m.

**Better approaches to consider**
- Athena + Glue Data Catalog versus DuckDB reading Parquet straight from S3: for about 2.2 GB of Parquet, DuckDB on the EC2 host can query S3 with no catalog to maintain, while Athena adds catalog, IAM and per-query setup. Decide at the first cloud smoke test.
- Keep DVC optional; the SHA-256 download manifest already gives file-level lineage.
- The notebook asks each user for their own email for SEC; the cloud pipeline still needs one team contact address.

### Guna: P4 notebook, P5 support matrix

1. P4: done. Notebook on `main` with sections 1–8 and real outputs, including the live agent run.
2. Done: Lokesh's review fixes and the agent fix (tools return differences).
3. P5: freeze the support matrix (trusts, months, metrics) with exact counts.
4. Send the Codelab data part to Shravya; record the video segment.

## 1. Ownership and working rules

| Member | Overall planned contribution | Final workstream |
| --- | --- | --- |
| Sai Lokesh | 25% | Application integration, AWS infrastructure, Docker and CI/CD |
| Guna | 25% | Sources, ingestion, transformation, provenance |
| Dhruvi | 25% | Reconciliation, metrics, independent numerical validation |
| Shravya | 25% | Agent, retrieval, guardrails, LLM evaluation |

- **Guna is the sole author/editor of the complete proposal notebook.** Others submit requirements, fixtures, or review feedback separately. They do not split or concurrently edit notebook cells.
- Each owner works independently against agreed output contracts and synthetic fixtures. Final integration has dependencies; early development should not require waiting for live data.
- Everyone owns their code tests, README section, references, and video segment. Shravya assembles the Codelab/video; she does not write everyone else's technical content.
- Guna checks source and data claims, not the entire team's prose. Sai Lokesh coordinates the assembled submission.
- Cross-review: Guna ↔ Dhruvi for numerical/data work; Sai Lokesh ↔ Shravya for application/agent integration.
- Record actual work and review contributions; 25% is a plan, not a reason to misstate completed effort. Rebalance work if estimates diverge.

## 2. Shared contracts — agree before parallel development

Sai Lokesh coordinates a short interface agreement on December 2. Guna confirms data fields; Dhruvi confirms units and eligibility; Shravya confirms evidence requirements. These contracts remain stable even if libraries change.

### Metric/check record

```json
{
  "trust_id": "DEMO_TRUST",
  "reporting_period": "2021-06",
  "metric_name": "ending_pool_balance",
  "computed_value": "1000.00",
  "reported_value": "1001.00",
  "unit": "USD",
  "difference": "-1.00",
  "tolerance": "0.00",
  "validation_status": "held",
  "reason_code": "VALUE_MISMATCH",
  "reason": "Synthetic values differ outside the example tolerance.",
  "evidence_references": ["DEMO_EVIDENCE_01"],
  "metric_definition_version": "demo-v1",
  "run_id": "synthetic-demo",
  "is_synthetic": true
}
```

The example is a schema fixture, not a production metric or tolerance policy. Use decimal-safe money handling. Define statuses consistently: `reconciled`, `held`, `unavailable`. Missing values are null with a reason, not zero. Evidence records identify source URL/accession, document hash, reporting period, source location and rule version. Group metrics also carry population/denominator and coverage.

### Review and agent records

- Review: event ID, case ID, reviewer ID, timestamp, decision, note, source/run version. Append-only; never overwrite validation status.
- Agent: observation, evidence IDs, possible explanation, missing information, next step, answer status, model/usage metadata. Explicitly distinguish mocked responses from live model results.
- UI and notebook use the same field names. Guna exports a fixture when ready; Sai Lokesh can develop against synthetic records beforehand.

## 3. Proposal work — due December 4

| ID | Owner | Task / deliverable | Acceptance criteria | Reviewer | Due | Status / evidence |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | Sai Lokesh | Repository and README assembly | Required sections present; four 25% planned shares; links and evidence labels correct | All | Dec 4 | Draft files prepared; team review pending |
| P2 | Sai Lokesh | Static UI and workflow | Trust overview, metric check, evidence, assistant example, and review flow; real saved cases distinguished from synthetic concept; held states preserved | Shravya | Dec 3 | Offline real-output preview implemented and browser-tested; team review pending |
| P3 | Sai Lokesh | Architecture, DFD, timeline and work allocation | Consistent with committed features; no unapproved tool proliferation | Guna | Dec 3 | Draft in README; review pending |
| P4 | Guna | Complete proposal notebook | Real source sample, parsing, audits, calculations, labeled pass/hold fixtures, export; runs top-to-bottom from documented setup | Dhruvi | Dec 3 evening | Done: sections 1–8 on `main` with real outputs and a live agent run |
| P5 | Guna | Sources and measured prototype evidence | Source manifest; exact volumes/coverage; existing claims reproduced or qualified; support matrix frozen | Dhruvi | Dec 4 morning | Pending |
| P6 | Dhruvi | Independent validation specification | Metric definitions, units, denominators, eligibility rules; expected outcomes for mismatch/missing/duplicate cases | Guna | Dec 3 | Pending; separate document, no notebook editing |
| P7 | Dhruvi | Evaluation, risks and KPIs | Deterministic and LLM test plans, measurable denominators, no unmeasured benefit claims | Shravya | Dec 3 | Pending |
| P8 | Shravya | Agent design and mocked response fixture | Tool schemas, bounded flow, citations, fallbacks; synthetic response clearly labeled | Sai Lokesh | Dec 3 | Pending; independent of notebook |
| P9 | Shravya | Codelab | Start outline immediately; integrate final notebook commands/results later; links and reproduction steps work | Guna | Dec 4 midday | Pending |
| P10 | All; Shravya assembles | Video, maximum 10 minutes | Each member presents own contribution; all required sections covered; final link accessible | Sai Lokesh | Dec 4 midday | Pending |
| P11 | Sai Lokesh coordinates | Submission audit and repository URL | Checklist below complete; submit before 4:00 p.m. ET | All | Dec 4, target 3:00 p.m. | Pending |

### Guna's notebook boundary

Guna owns all cells, sequencing, setup, explanations and exported results. It should include one real-data ingestion/cleaning example and synthetic reconciliation edge cases as needed. A partial real sample cannot be reconciled to a full-pool reported total. Do not make model credentials or the final cloud deployment a dependency of the proposal notebook; mocked agent output is acceptable when labeled.

Dhruvi designs checks independently and reviews completed outputs. Shravya supplies the proposed response schema/example as a separate artifact. Sai Lokesh consumes the exported records for the UI. Guna need not wait for those artifacts to demonstrate ingestion and deterministic checks.

### README section owners

| Owner | Sections |
| --- | --- |
| Sai Lokesh | Submission links, team table, title/objectives/scope/stakeholders, diagrams, timeline, responsibilities, conclusion |
| Guna | Data sources, measured volume, ingestion/transformation, proof of concept, source references |
| Dhruvi | Problem details, metric/reconciliation definitions, tests, KPIs, numerical risks |
| Shravya | Agent/retrieval, guardrails, model evaluation, token/cost plan, Codelab/video links |

Tool-stack changes are jointly checked for consistency. Coordinate section edits or use small branches/PRs; do not let documentation conflicts block independent implementation.

### Proposal submission checklist

- [ ] Four-member team arrangement accepted if not already confirmed; template alone is not evidence of a restriction.
- [ ] Every member confirms the required attestation; planned shares sum to 100%.
- [ ] Trust/period/metric support matrix and source-volume claims verified or explicitly qualified.
- [ ] Real-data notebook example and clearly labeled synthetic cases are distinguishable.
- [ ] Notebook reruns from documented setup; no private paths or embedded secrets.
- [ ] Both diagrams, baseline stack and independent work ownership are consistent.
- [ ] Confirm whether metadata/text retrieval satisfies the embedding/vector subsection; record the answer and update scope if needed.
- [ ] Codelab and video linked; video no more than 10 minutes; links accessible to the grader.
- [ ] Everyone's technical sections and references complete; no misleading completed-work claims.
- [ ] Final UI demo uses compatible fields; unsupported historical mockup screens do not imply committed features.
- [ ] All README pending submission links resolved; repository URL submitted before deadline.

## 4. Final project work — core commitment

| ID | Owner | Deliverable | Acceptance criteria | Dependency | Due | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F1 | Guna | Versioned source manifest and downloader | Accessions, periods, amendments, URLs, hashes; shared rate limit, retry/backoff; reruns do not duplicate files | Frozen support matrix | Dec 6 | Planned |
| F2 | Guna | Streaming transformation and cloud batch | Explicit schema, missing-value handling, audited counts, Parquet in Amazon S3; reproducible command | F1 | Dec 8 | Planned |
| F3 | Dhruvi | Metric definitions and reconciliation engine | Independently calculated fixtures pass; wrong-period sources held; per-metric eligibility retained | Contract; fixtures first, then F2 | Dec 8 | Planned |
| F4 | Dhruvi | Athena analytical views | Parallel transformations; supported balance/delinquency trends and group rates; denominators and coverage visible | F2, F3 | Dec 10 | Planned |
| F5 | Sai Lokesh | API and application | Filters, evidence, eligible metrics, review forms, exports; loading/unavailable/error states; no unsupported figures | Contract; fixtures first, then F4 | Dec 10 | Planned |
| F6 | Sai Lokesh | AWS infrastructure, Docker, GitHub Actions and deployment | EC2/S3/IAM plus Docker Hub setup; Dockerfiles/Compose; OIDC CI builds/tests/deploys; CloudWatch logs, rollback and teardown; reviews survive restart | Container scaffolds; F5 | Dec 11 | Planned |
| F7 | Shravya | Typed agent tools and retrieval | Version-filtered evidence; approved parameterized tools only; small supported question set | Contract; fixtures first, then F3/F4 | Dec 9 | Planned |
| F8 | Shravya | Agent, guardrails and usage log | Bounded calls, valid citations/numbers, abstention, timeout fallback; usage and cost tracked | F7; working provider access | Dec 11 | Planned |
| F9 | Dhruvi + Guna | Data and numerical evaluation | Independent tests and sampled source inspection; exclusions/coverage explained; run evidence retained | F2–F4 | Dec 13 | Planned |
| F10 | Shravya + Sai Lokesh | Agent/application evaluation | Frozen minimum 20-case set; numerical grounding and abstention scored; API failures exercised | F5–F8 | Dec 13 | Planned |
| F11 | All; Sai Lokesh coordinates | End-to-end acceptance | Real supported case plus held case; source → checks → UI → agent → persistent review; review cannot release held metric | F9, F10 | Dec 14 | Planned |
| F12 | All | Freeze and final delivery | Dec 15 feature freeze; fix confirmed defects; complete Codelab, video, metrics, references and costs | F11 | Dec 18 | Planned |

Sai Lokesh owns AWS infrastructure and access configuration (EC2, S3, IAM), Docker/Compose packaging, Docker Hub registry credentials/images, GitHub Actions (AWS OIDC plus separate Docker Hub token), deployment/rollback, CloudWatch, and cost/teardown documentation. Guna owns data-processing code, stage commands and resource requirements; he does not own the AWS infrastructure. Dhruvi owns Athena SQL and Glue catalog schema definitions; Sai Lokesh provisions access. Shravya owns model integration and application-level failure handling; Sai Lokesh configures deployment secrets.

**Optional DVC ownership:** Sai Lokesh configures the S3 remote, stage wiring and CI integration if the team adopts DVC. Guna supplies ingestion/transformation commands and dependencies; Dhruvi supplies analytical dependencies. Require one reproducible tracked run before calling DVC implemented. Do not put the 97 GB source corpus in Git or duplicate storage without a reason. Existing manifests and stage commands remain the baseline.

**Workload balance:** infrastructure replaces the earlier generic deployment assignment; it is not an unlimited extra workstream. Dhruvi supplies ready-to-use analytical outputs and Shravya supplies the assistant/API handler to reduce Sai Lokesh’s integration burden. Re-estimate F5/F6 at the first cloud smoke test; defer DVC and feature stretch if the cloud workload exceeds capacity.

## 5. Effort estimates and balancing

These are planning estimates, not recorded hours or an interpretation of the instructor's time guidance. Confirm whether the course's approximate-hour expectation is per team or per student. Record earlier completed work separately; do not count it twice.

| Member | Proposal work estimate | Final core implementation | Final tests/integration | Final documentation/demo | Optional stretch reserve |
| --- | --- | --- | --- | --- | --- |
| Sai Lokesh | 10–14 h | 16 h | 8 h | 4 h | Up to 4 h |
| Guna | 10–14 h | 16 h | 8 h | 4 h | Up to 4 h |
| Dhruvi | 10–14 h | 16 h | 8 h | 4 h | Up to 4 h |
| Shravya | 10–14 h | 16 h | 8 h | 4 h | Up to 4 h |

Totals: proposal 40–56 team-hours; final core 112 team-hours; optional stretch up to 16 additional team-hours. These estimates depend on how much reported existing code is reusable. They are not proof of equal effort. At the December 4 and December 8 checkpoints, compare actual remaining work and rebalance tasks. Protect the complete notebook owner from unrelated proposal assembly work. Cut stretch before tests when capacity is tight.

## 6. Optional stretch — one filing revision impact case

**Goal:** show how an original and revised filing change selected metrics and invalidate dependent outputs. This extends the same core workflow instead of creating a second product.

| Member | Bounded contribution |
| --- | --- |
| Guna | Preserve and identify one suitable original/revised source pair |
| Dhruvi | Compare supported metrics and recompute affected eligibility |
| Sai Lokesh | Add a before/after evidence view |
| Shravya | Produce a grounded change explanation from the comparison |

Start only after F11 passes, no critical defects remain, and effort fits before the December 15 freeze. Stop at the freeze even if incomplete; document it as deferred. If a suitable real pair is unavailable, use a labeled synthetic revision test, not a claimed real amendment result. This stretch is optional, not part of core acceptance or a presumed requirement for a four-person team.

Forecasting, broad benchmark ranks, automatic cause learning, and extra infrastructure are not additional stretch commitments.

## 7. Completion gates

### Core application acceptance

- [ ] A fresh documented run produces auditable supported data and source lineage.
- [ ] Athena transformations and published metric eligibility are reproducible.
- [ ] Missing/wrong-period/unresolved values cannot leak into the UI or assistant as valid metrics.
- [ ] Dashboard and evidence screens work for at least one real supported case and one held case.
- [ ] Agent executes live bounded tools/model calls in final delivery; mocked cases remain labeled.
- [ ] Review decisions persist and do not directly change validation results.
- [ ] REST endpoints, user-facing app and cloud deployment are demonstrated.
- [ ] Deterministic tests pass; frozen agent evaluation and performance/cost results are reported honestly.
- [ ] Codelab, setup, diagrams, references and final video reflect the delivered system.

### Scope and tool change log

| Date | Proposed change | Reason | Affected owner / contract | Effort and scope impact | Team decision |
| --- | --- | --- | --- | --- | --- |
| December 2 | Replace GCP baseline with AWS; assign infrastructure, Docker and CI/CD to Sai Lokesh | User preference and existing cloud experience | All diagrams, storage/query/deployment interfaces | EC2 + S3 + Athena baseline; DVC optional; re-estimate integration effort | AWS preference confirmed; implementation planned |
| Pending | Freeze model/provider and exact parsing libraries | Verify existing code and cloud access | Guna / Shravya / Sai Lokesh | No core-feature change intended | Pending smoke tests |
| December 3 | Retrieval: embeddings of Exhibit 103 passages in an embedded Chroma vector store, combined with keyword search | Brief's architecture must cover embedding and vector pipelines, and its stack lists Chroma; corpus is about 40 definitions per trust | Shravya; Guna (passages in batch job); Sai Lokesh (stack table) | Small: one embedding model, Chroma runs inside the API process | Decided by Guna; Shravya to confirm |
| December 3 | Front end: React instead of Streamlit | Team decision for a full web application | Sai Lokesh | Larger front-end effort; FastAPI unchanged | Decided by Guna; Sai Lokesh to confirm |
| December 3 | Orchestration: Apache Airflow for the monthly batch and backfill | Monthly schedule, retries and backfill; a DAG draft exists from the feasibility work | Guna (pipeline steps); Sai Lokesh (hosting) | Originally proposed Airflow; December 4 review selects Python runner + systemd instead to reduce hosting/memory | Superseded by December 4 decision below |

Routine library substitutions can proceed within the agreed contract and be recorded. Changes to committed features, supported data, validation rules or delivery dates need an explicit team decision and, where they change the submitted commitment, instructor/TA renegotiation. Keep the current proposal and workplan aligned.


## 8. December 4 resource and budget update

The README §10 is the authoritative cost model. **Docker Hub replaces ECR.** AWS provisioning, Docker Hub integration, Docker, GitHub Actions, deployment/rollback, monitoring, systemd timer and optional DVC remain Sai Lokesh's responsibilities. AWS OIDC does not replace the Docker Hub registry token.

### Tool review decisions before implementation

- Remove Airflow from baseline: Guna supplies restartable stage commands, bounded retries, checkpoint manifests and backfill arguments; Sai Lokesh owns the single-run lock/timer/container execution. Keep an existing DAG only as optional reference, not required hosting.
- Keep React/FastAPI, embedded Chroma and batch open-source embeddings; no hosted vector database. NumPy exact search and Streamlit are viable alternatives, but switching again requires evidence that it reduces delivery work without dropping rubric coverage.
- Keep Athena/Glue catalog for cloud distributed SQL; DuckDB for local tests. No Glue crawler/ETL, ElastiCache, RDS, NAT gateway, ALB, EKS or EMR.
- DVC stays optional; do not add it before reproducible manifests/stages and a working app. No local LLM unless it passes the same quality and total-cost evaluation.
- SQLite quota ledger is local persistent state for the single API host, not another cloud service. Reviews/evidence remain in S3. In-memory caching is not a durable quota mechanism.

### Explicit owner tasks

| ID | Owner | Task | Acceptance evidence / due |
| --- | --- | --- | --- |
| B1 | Sai Lokesh | Confirm Docker Hub visibility/plan/pull allowance; configure scoped tokens | Tagged image push/pull and digest rollback; no ECR resource; Dec 5–6 |
| B2 | Sai Lokesh | Provision documented minimal AWS resources | EC2/EBS/S3/IAM/network/SSM, query access, four alarms, two custom metrics, 7-day logs and budget notifications; inventory with region/start time; Dec 6–8 |
| B3 | Guna | Restartable bounded batch runner | One-file stage commands, source-version integrity, bounded retries, global SEC limiter, concurrency/memory recommendation and backfill manifest; Dec 6–8 |
| B4 | Sai Lokesh + Guna | Capacity smoke test | Peak RSS and CPU credits for app plus one parser; choose medium/large from measured headroom, cap concurrency, rerun costs; Dec 8 |
| B5 | Dhruvi | Athena workgroup usage and precomputed metrics | Actual bytes scanned per pipeline run; limit/partition tests; no double-counted compute; Dec 8–10 |
| B6 | Shravya | Agent budget enforcement | All call/retry/repair tokens count; model allowlist, deadline, pre-call reservation, conservative timeout handling, invalid output withheld; tested before live integration |
| B7 | Sai Lokesh + Shravya | Authenticated quotas and persistent ledger | 1 active/user, 2 global; 20/user/day, 80 total/day; atomic concurrent reservations, restart persistence and cache isolation tests; Dec 10–12 |
| B8 | All; Sai Lokesh assembles | Actual versus estimate report | AWS usage + provider usage, exact runtime/retained storage, p50/p95 agent cost/latency, exclusions and remaining uncertainty; Dec 14–18 |

### Budget and limits to explain to the professor

- **Shared infrastructure**, not per-user pricing: 14 days / 336 hours, us-east-1, one host, 30 GiB EBS, 105 GB S3 allowance, 0.25 TB Athena scans. $20.28 AWS with t3.medium; $34.25 alternative with t3.large. Docker Hub/GitHub charges excluded only if existing allowance covers use.
- No Airflow in either scenario. Instance capacity is provisional until smoke-tested. Standard CPU credit mode avoids surplus charges but may throttle. Storage/IP costs continue if retained after stopping EC2.
- AI: reference Haiku rates $0.10/M input and $0.50/M output; 30,000 cumulative input and 4,000 cumulative output per investigation = $0.005 reference envelope. 1,120 investigations over 14 days = $5.60 conditional envelope. Six model calls and six tools maximum; repair/retries within budget, not extra.
- Combined reference scenario $25.88, larger-host alternative $39.85. Operational reserve $50 is contingency, not forecast or an AWS hard cap. Separate model reserve $10; app/provider accounting required because external model spend is absent from AWS Budgets.
- Final runtime limits/quotas are **planned**, not implemented by editing these documents. Build adversarial long-chat/retry/concurrency tests before claiming enforcement. Stop rather than exceed known remaining budget; unknown pricing must fail closed.
- Capture all excluded charges if introduced: domain/DNS, premium account plans, egress, snapshots, additional object versions, paid endpoints/dashboards, KMS or extra hosts. Keep precision of calculation separate from confidence in assumptions.

### Updated decision record

| Date | Decision | Owner / impact | Status |
| --- | --- | --- | --- |
| Dec 4 | Use Docker Hub instead of ECR | Sai Lokesh; token separate from AWS OIDC; update CI/deploy diagrams | User-approved registry choice; implementation pending |
| Dec 4 | Python runner + systemd instead of baseline Airflow | Guna: runner; Sai Lokesh: timer/hosting; lower memory footprint | Simplified plan after necessity review; no pipeline code changed |
| Dec 4 | Keep embedded retrieval and React; no additional managed cache/database | Shravya/Sai Lokesh; benchmark model memory; keep quota ledger local | Planned |
| Dec 4 | Add explicit quantity-based budget and enforceable AI quotas | All; README §10; measurement before final cost claims | Documented; controls not yet implemented |


## 9. Orchestration reassessment and course/enterprise boundary

The [deployment decision](docs/deployment_decision.md) supersedes the blanket Airflow omission in §8. **Keep Airflow as preferred conditional orchestration for scheduled ingestion and backfills, not an approved existing implementation.** Main, remote branches/history and searched project files do not contain the referenced DAG. Guna must supply it; only its older build-map description was reviewed. Do not claim a code review or working backfill until the source and invoked stages are available.

| Task | Owner / reviewer | Done when |
| --- | --- | --- |
| Supply `dags/read_the_loans_dag.py` and invoked modules | Guna / Sai Lokesh | Source committed, pinned environment, no forecast branches outside agreed scope |
| DAG import, interval and backfill review | Guna + Sai Lokesh / Dhruvi | Explicit timezone/catchup, bounded trust/period params, two-period backfill selects correct source versions |
| Retry/idempotency/concurrency gate | Guna / Dhruvi + Sai Lokesh | Failed-stage rerun produces no duplicates/partial publication; shared SEC limiter and scheduled/backfill task pool tested |
| Airflow hosting option B | Sai Lokesh / Guna | Separate scheduler/batch t3.large, 20 GiB EBS, LocalExecutor + local PostgreSQL metadata, private admin access, restart/backup and memory tests |
| Cache/evidence freshness | Shravya / Dhruvi | Corrected/backfilled runs invalidate affected answers and maintain provenance |
| Select A or B before deployment | Team; Sai Lokesh records | A: $25.88 combined; B: $57.14 combined reference 14-day scenario; exact resource measurements recorded; one scheduler active |

If the DAG gate is not met in time, ship option A (CLI + systemd) and describe Airflow as deferred. Do not block the core application or silently add missing DAG behavior to the proposal notebook. All B infrastructure remains planned; no AWS resources are created by this document.

Enterprise growth (shared PostgreSQL, queue/workers, load balancer/replicas, optional distributed cache, managed orchestration/private networking) is a separate design, not additional course work assigned to Sai Lokesh. Tool decisions and triggers, including ECR, DVC, LangGraph, MCP, local models, Spark/EMR, Grafana and infrastructure-as-code, are listed in the linked review. Prior §8 resource costs describe option A only. B adds $31.2692 AWS and uses a $70 contingency reserve; model quotas remain unchanged.

## December 4 integration status

Sai completed the static real-output preview, generator, notebook follow-up review and his proposed walkthrough script. See `docs/sai_proposal_walkthrough.md` for the remaining ordered tasks and `docs/submission_checklist.md` for submission gaps. P2 is ready for team review; P1/P11 remain open for actual Codelab/video links and final access/submission checks. No final React/API/cloud implementation is implied. Guna retains sole notebook ownership. Live agent integration remains blocked by missing-input/grounding/runtime safeguards; the proposal preview uses scripted explanations only.

## Sai proposal handoff — Codelab module prepared

`docs/sai_codelab.md` is ready for team review and Shravya’s assembly. P2 implementation/browser checks are complete; team acceptance remains pending. P3 diagrams and the deployment explanation are drafted; architecture selection and AI provider/rate confirmation remain open. Next Sai tasks: record the application/deployment video segment, integrate the assembled Codelab/video links (P1), verify access and complete the submission audit (P11). Preparing this module does not mark P9/P10 or the actual submission complete.

Sai’s two-minute script and personal/project HTML preparation pages are prepared and browser-tested. Recording, Shravya’s assembly, actual Codelab/video links and final submission remain pending. The defense guide explicitly separates demonstrated outputs, team-reported corpus results and planned implementation.
