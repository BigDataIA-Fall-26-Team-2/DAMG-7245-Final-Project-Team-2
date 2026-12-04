# Orchestration, tool necessity and deployment decision

Reviewed December 4, 2026 against main `1a63a1b`. This is a planning review, not deployed infrastructure or a DAG code approval.

## 1. Evidence and Airflow decision

The fetched main and remote validation-spec branch, repository history, and searched local project/Desktop files do **not** contain Guna's `dags/read_the_loans_dag.py`. The earlier build-map document describes it as **written, never run**, with a 20th-of-month 06:00 schedule and this ordering: cohort → plan → ingest → re-reconcile; loss-plan → loss-ingest; collect → metrics/loss test → report. This is a description, not executable code evidence. The author has been asked for the actual file/location; no scheduler, dependency, retry or backfill behavior has been verified.

**Decision: retain Airflow as the preferred conditional orchestration option for scheduled runs and bounded backfills, not as approved existing implementation.** It manages dependencies, run history and retries across trust-months; it does not provide application request scaling or data-processing capacity. The fallback course deployment remains the tested Python CLI with a single-run lock and systemd timer. Do not run both schedulers for the same pipeline.

The described DAG includes loss forecasting/testing work that is now outside core scope. It must be narrowed before adoption. A monthly trigger alone does not prove historical backfill support. The 20th may miss late filings and amendments until the next scan; discover by accession/version watermark and explicitly rescan an overlap window. Distinguish discovery execution date, reporting period, Airflow logical date and backfill parameters. Do not repeatedly process the entire cohort for every logical date.

## 2. DAG acceptance gate — Guna and Sai Lokesh

1. Commit the DAG and its invoked stage code, pinned Airflow/provider dependencies, setup and runnable tests. No notebook execution as the production stage interface.
2. Import/parse with the pinned Airflow version; no network calls, full data reads or secrets during DAG import. Set explicit timezone/start date/catchup policy.
3. Each run accepts a bounded trust list and reporting-period range, or a versioned discovery manifest. Backfill dry run lists exactly the selected work.
4. Demonstrate one scheduled run, a two-period historical backfill, a failed-stage retry and a repeat run without duplicate outputs.
5. Process immutable accession/version inputs; publish a completed run atomically. A failed or retried task must not expose partially updated metrics.
6. Define idempotency keys, stage timeouts, bounded transient retries, and safe behavior for missing/not-yet-filed data. A missing monthly filing is not necessarily a failed download.
7. Limit both scheduled and backfill active runs; configure a task pool shared across both. Apply a global SEC rate limiter across processes/hosts. Start with one parser task, increase only after memory measurements.
8. Pass paths/manifests through XCom, not loan DataFrames. Keep raw and processed artifacts in S3; tasks must not depend on another worker's temporary file.
9. Persist PostgreSQL Airflow metadata and logs; test restart and restore. Do not use the API's SQLite quota ledger as Airflow's metadata database.
10. Bind Airflow administration privately through Systems Manager/tunnel; no public scheduler UI. Pin Docker images and preserve credential boundaries. A sample Compose file is not a hardened enterprise deployment.
11. Remove forecast/loss-test branches unless separately approved. Keep reconciliation and continuity dependencies explicit; chronological analytics cannot assume all trust-months are independent.
12. Record peak memory, CPU-credit/throttling, runtime, disk, logs and total cost. The presence of a DAG file is not gate completion.

Official Airflow documentation distinguishes backfill reprocessing policies and backfill concurrency from ordinary DAG runs. See [backfill](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/backfill.html). Docker guidance recommends at least 4 GB, ideally 8 GB, and warns that its quickstart is not production-hardened: [Docker deployment guidance](https://airflow.apache.org/docs/apache-airflow/stable/howto/docker-compose/).

## 3. Course deployment versus enterprise expansion

### A — deliverable fallback / current course baseline

One EC2 t3.medium (capacity provisional), React static frontend/reverse proxy, FastAPI, bounded agent, embedded Chroma and SQLite quota ledger; separately executed Python pipeline; S3, Athena/Glue catalog, Docker Hub, GitHub Actions, CloudWatch/SNS and Budgets. No Airflow is required to complete the core application if the gate fails. CLI stages remain reusable if Airflow is added later. Bounded authenticated team access, not high availability.

### B — preferred course orchestration option after DAG gate

Keep the application host above. Add one dedicated t3.large scheduler/batch host with Docker Compose, a pinned Airflow LocalExecutor deployment and PostgreSQL metadata container on persistent EBS. No Celery/Redis required for this single-worker-host course topology. Run one resource-limited parser at a time initially. The second host isolates scheduler/backfill failures and memory pressure from the application; it is not an enterprise HA deployment. PostgreSQL here is Airflow metadata only, not a new public application database. If local parser work starves scheduling, move jobs to separate workers and reprice before committing.

```mermaid
flowchart TB
    GH[GitHub Actions] --> HUB[Docker Hub: versioned images]
    HUB --> APP[Course app EC2: React, FastAPI, agent]
    HUB --> ORCH[Conditional batch EC2: Airflow LocalExecutor]
    ORCH --> META[(Local PostgreSQL metadata on EBS)]
    ORCH --> JOB[Bounded Python stages]
    SEC[SEC EDGAR] --> JOB
    JOB --> S3[(S3: versioned files, evidence, reviews)]
    S3 --> ATH[Athena and Glue catalog]
    ATH --> APP
    APP --> MODEL[Allowlisted model and usage ledger]
    APP --> S3
    ORCH --> LOG[CloudWatch and alerts]
    APP --> LOG
    CLI[Fallback CLI plus systemd: option A only] -.-> JOB
```

Choose A or B; the fallback trigger is disabled when Airflow is active. No resources are provisioned by this decision document.

### Enterprise target — NOT part of the course bill or delivery promise

Separate stateless API replicas, async investigation workers and durable jobs, shared transactional users/reviews/quotas, managed or independently operated orchestration, scalable batch workers, private networking, centralized identity and audited deployment. Size against measured concurrent requests, data volume, availability and recovery objectives. Do not quote an enterprise total without those inputs. No assumption that 129 trusts cost the same as 12.

```mermaid
flowchart LR
    USERS[Authenticated users] --> LB[Load balancer and API replicas]
    LB --> DB[(Shared PostgreSQL: users, jobs, reviews, quotas)]
    LB --> QUEUE[Durable investigation queue]
    QUEUE --> WORKERS[Agent workers with shared budgets]
    WORKERS --> DB
    WORKERS --> LLM[Model provider]
    ORCH[Managed or HA Airflow] --> BATCH[Independent scalable batch workers]
    BATCH --> S3[(Versioned data lake)]
    S3 --> ATH[Athena analytical views]
    ATH --> LB
    CACHE[Optional shared cache] -.-> LB
```

## 4. Reassessment of every omitted tool category

| Tool/category | Course decision | Enterprise trigger / alternative |
| --- | --- | --- |
| Airflow | Conditional option B after evidence gate | Retain when scheduled/backfill dependencies and operations justify it; managed Airflow/HA hosting needs separate pricing |
| ECR | Remains omitted; Docker Hub approved | Consider if AWS IAM/private registry governance or image distribution requires it; not mandatory at scale |
| ElastiCache/Redis | Omit; bounded local caches | Shared cache only after cache-miss/latency evidence across replicas; never sole authoritative quota/review store |
| RDS/PostgreSQL | No managed DB; SQLite app quotas and S3 review events; local PostgreSQL only for Airflow metadata in B | Shared transaction consistency across API replicas requires managed/shared DB, backups and migration plan before scaling out |
| Queue/SQS | No managed queue for bounded synchronous course agent | Add durable jobs/workers if p95 latency, concurrency or disconnect/retry behavior requires async; idempotent consumption and poll/status API |
| ALB/auto-scaling | Omit for one app host | Add with multiple API instances or availability requirement; budget base hourly, capacity and IPv4 charges |
| NAT/private endpoints | Omit from course public-host design | Add only with defined private networking/egress requirements; include endpoint/NAT hourly and data processing costs |
| ECS/Fargate | Omit; Docker Compose suffices | Consider for independent API/worker deployment, scaling and isolation; no need to jump directly to Kubernetes |
| EKS/Kubernetes | Omit | Only if organization already runs it or workload/operational requirements justify its complexity |
| EMR/Spark/Glue ETL | Omit; Python bounded parsing + Athena | Adopt when measured multi-node transformation needs exceed a host; justify against byte/row volume, elapsed time and memory |
| Glue crawler | Omit; explicit schemas/partitions | Add only for discovery needs outweighing predictable schema control |
| Managed vector DB/OpenSearch | Omit; Chroma embedded | Shared corpus volume, tenant filters, concurrent updates or retrieval SLAs may require remote service; benchmark first |
| LangGraph | Optional, not required for current bounded loop | Useful for complex resumable agent state/branching; does not replace policy and budget enforcement |
| MCP server | Omit; typed internal tools | Add for interoperability with multiple independent clients; not necessary to expose internal functions |
| DVC | Optional | Useful if data/model dependency reproducibility exceeds current manifests; ownership Sai Lokesh, stage definitions Guna/Dhruvi |
| Local LLM/GPU | Omit | Benchmark accuracy, latency and total GPU/operations cost at sustained demand; zero API fees is not zero cost |
| Full toxicity model | Conditional on evaluation | Scope/input checks retained; add model only for observed unmet moderation needs, with resource measurement |
| Grafana/Prometheus | Omit; CloudWatch covers small deployment | Add for cross-service metrics/operations requirements, not extra dashboard branding |
| Streamlit | Viable alternative; retain React decision | Simpler internal UI, but switching again creates rework; both can support real tools |
| Bedrock | Not required | Consider for IAM/governance/model access; re-evaluate exact model pricing and availability |
| Terraform/CloudFormation | Not mandatory extra platform | Small repeatable infrastructure script acceptable; prefer IaC when reproducibility/change review grows; no false claim it is already present |

## 5. Cost scenarios — 14 days, shared project, not per user

Same December 4 assumptions/rates/exclusions as README §10: us-east-1 Linux On-Demand, 336 running/allocated hours, Standard CPU credits, 105 GB S3 allowance, 0.25 TB Athena scans, Docker Hub existing allowance, no taxes/credits. Scenario A remains $20.2753 AWS + $5.60 conditional reference AI = **$25.88**. A larger single app host without Airflow remains **$39.85** combined; it is not option B.

**Option B adds a dedicated scheduler/batch host; do not replace or double-count the app host.**

| Increment over A | Quantity × rate | USD |
| --- | --- | ---: |
| t3.large scheduler/batch | 336 × $0.0832/h | 27.9552 |
| Second public IPv4 | 336 × $0.005/h | 1.6800 |
| Scheduler EBS gp3 | 20 GiB × $0.08 × 14/30 | 0.7467 |
| Two additional custom metrics | 2 × $0.30 × 14/30 | 0.2800 |
| Two additional standard alarms | 2 × $0.10 × 14/30 | 0.0933 |
| Additional log ingestion | 1 GB × $0.50 | 0.5000 |
| Additional retained logs | 1 GB × $0.03 × 14/30 | 0.0140 |
| **Increment** | | **31.2692** |
| **B total AWS** | $20.2753 + $31.2692 | **51.5445** |
| **B total including reference AI** | + $5.60 | **57.14** |

Budget reserve: **$70 for B**, compared with $50 for A; reserve is not a hard cap or expected invoice. Both scenarios share the same total analytical workload assumption; scheduling it twice doubles work, not capacity. If extra backfills increase scans/logs/requests, update those quantities. Airflow has no license fee; its compute/storage/metadata operations are not free. Raw data is not copied to scheduler EBS. Backup metadata to S3 within the storage/request envelope or add its actual retained size. 8 GiB is an initial test size, not a capacity guarantee.

For enterprise expansion, estimate separately using: sum(instance-hours × rate) + retained storage + load-balancer-hours/capacity + DB instance/storage/backup usage + queue requests + cache capacity + network processing/egress + orchestration + query scans + inference. Freeze region, availability, concurrency, recovery, data scale and retention before supplying dollar amounts. Current course cost must never be presented as enterprise production cost.

## 6. Responsibilities and next evidence

Guna: provide the actual DAG and callable modules, remove out-of-scope branches, demonstrate interval/version correctness and retries. Sai Lokesh: review task execution/permissions, host separation, metadata persistence, single-run control, cost measurements and safe deployment. Dhruvi: reconcile before/after backfill and validate continuity dependencies. Shravya: regression-test evidence freshness and ensure backfills invalidate answer caches correctly.

Until the missing DAG is supplied, the code review is **blocked by missing source**, while this architecture/resource review is complete. Do not mark the DAG tested or deployed. The next decision is gate A versus B, based on actual import, failure/retry, idempotency and resource evidence—not another tooling preference change.
