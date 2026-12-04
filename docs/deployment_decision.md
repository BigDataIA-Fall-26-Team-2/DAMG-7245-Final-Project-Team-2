# Scheduling, tool necessity and deployment decision

Reviewed December 4, 2026. This is a planning review, not deployed infrastructure.

## 1. Scheduling decision

**Decision: no Airflow.** The monthly batch runs as reusable Python stages with a single-run lock, started by a systemd timer on the application host, plus an explicit backfill command for a bounded trust list and period range. Lenders file once a month and the work is one bounded batch, so a scheduler service, its metadata database and a second host add cost and operations without benefit.

Requirements for the runner (Guna: stages; Sai Lokesh: lock, timer and container execution):

1. Each run accepts a bounded trust list and reporting-period range, or a versioned discovery manifest; a dry run lists exactly the selected work.
2. Demonstrate one scheduled run, a two-period backfill, a failed-stage retry and a repeat run without duplicate outputs.
3. Process immutable accession/version inputs and publish a completed run atomically; a failed or retried stage must not expose partially updated metrics.
4. Bounded transient retries, stage timeouts and safe behavior for not-yet-filed data; one global SEC rate limit.
5. Record peak memory, runtime, disk, logs and cost.

## 2. Course deployment versus enterprise expansion

### Course deployment

One EC2 t3.medium (capacity provisional), React static frontend/reverse proxy, FastAPI, bounded agent, embedded Chroma and SQLite quota ledger; Python pipeline started by a systemd timer; S3, Athena/Glue catalog, Docker Hub, GitHub Actions, CloudWatch/SNS and Budgets. Bounded authenticated team access, not high availability. No resources are provisioned by this decision document.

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
    ORCH[Managed scheduler] --> BATCH[Independent scalable batch workers]
    BATCH --> S3[(Versioned data lake)]
    S3 --> ATH[Athena analytical views]
    ATH --> LB
    CACHE[Optional shared cache] -.-> LB
```


## 3. Reassessment of every omitted tool category

| Tool/category | Course decision | Enterprise trigger / alternative |
| --- | --- | --- |
| Airflow | Omit; systemd timer and backfill command | Consider a managed scheduler only when many interdependent pipelines need run history and dependency management |
| ECR | Remains omitted; Docker Hub approved | Consider if AWS IAM/private registry governance or image distribution requires it; not mandatory at scale |
| ElastiCache/Redis | Omit; bounded local caches | Shared cache only after cache-miss/latency evidence across replicas; never sole authoritative quota/review store |
| RDS/PostgreSQL | No managed DB; SQLite app quotas and S3 review events | Shared transaction consistency across API replicas requires managed/shared DB, backups and migration plan before scaling out |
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

## 4. Cost scenario — 14 days, shared project, not per user

Same December 4 assumptions/rates/exclusions as README §10: us-east-1 Linux On-Demand, 336 running/allocated hours, Standard CPU credits, 105 GB S3 allowance, 0.25 TB Athena scans, Docker Hub existing allowance, no taxes/credits. $20.2753 AWS + $5.60 conditional reference AI = **$25.88**; a larger t3.large host gives **$39.85** combined. Budget reserve: **$50**; a reserve is not a hard cap or expected invoice.

For enterprise expansion, estimate separately using: sum(instance-hours × rate) + retained storage + load-balancer-hours/capacity + DB instance/storage/backup usage + queue requests + cache capacity + network processing/egress + orchestration + query scans + inference. Freeze region, availability, concurrency, recovery, data scale and retention before supplying dollar amounts. Current course cost must never be presented as enterprise production cost.

## 5. Responsibilities

Guna: restartable stage commands, bounded retries, checkpoint manifests and backfill arguments. Sai Lokesh: single-run lock, systemd timer, container execution, cost measurements and safe deployment. Dhruvi: reconcile before/after backfill and validate continuity dependencies. Shravya: regression-test evidence freshness and ensure backfills invalidate answer caches correctly.
