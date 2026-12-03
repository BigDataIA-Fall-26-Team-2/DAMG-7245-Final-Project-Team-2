# Read the Loans

**An evidence-based workspace for reconciling public auto-loan disclosures**
DAMG 7245 · Big Data and Intelligent Analytics · Fall 2026

> **Proposal draft for team review.** This document separates planned delivery from prototype evidence. It does not claim that the cloud pipeline, agent, or application is already deployed. Each owner must verify their section before submission.

| Item | Date / location |
| --- | --- |
| Proposal submission | December 4, 2026, 4:00 p.m. ET |
| Planned code freeze | December 15, 2026 |
| Final delivery | December 18, 2026 |
| Team work allocation | [workplan.md](workplan.md) |
| Codelab | **Pending — Shravya to add the completed link** |
| Proposal notebook | **Pending — Guna to add the completed notebook link** |
| Proposal video, maximum 10 minutes | **Pending — team recording; Shravya assembles and links** |
| Static interface prototype | [Open/download the HTML mockup](mockup/read-the-loans.html) — synthetic data and scripted assistant responses; download and open in a browser |

The brief's timeline subsection mentions December 19, while its final-delivery table says December 18. We plan against the earlier date unless the instructor clarifies otherwise.

## Team and attestation

| Member | Primary final-project responsibility | Planned contribution |
| --- | --- | --- |
| Sailokesh | Application integration, AWS infrastructure, Docker and CI/CD | 25% |
| Guna | Data engineering and source provenance | 25% |
| Dhruvi | Reconciliation, analytics, and numerical validation | 25% |
| Shravya | Agent, evidence retrieval, and LLM evaluation | 25% |
| **Total** | | **100%** |

These are planned shares of the overall work, not measured completed contributions. We will maintain evidence of actual contributions and update the final statement accordingly. Guna owns the **entire proposal notebook**; other members work on independent deliverables and review its completed outputs without jointly editing it.

**Required attestation — each member must confirm before submission:**

**WE ATTEST THAT WE HAVEN'T USED ANY OTHER STUDENTS' WORK IN OUR ASSIGNMENT AND ABIDE BY THE POLICIES LISTED IN THE STUDENT HANDBOOK.**

## 1. Title

Read the Loans: Evidence-Based Reconciliation of Public Auto-Loan Disclosures.

## 2. Introduction

### 2.1 Background

Credit analysts monitoring public auto-loan securitizations work with both detailed loan records and periodic servicer/distribution reports. Comparing them requires aligning reporting periods, interpreting field definitions, calculating consistent metrics, and retaining evidence for discrepancies. Agreement between these disclosures establishes consistency for selected metrics; it does not prove that underlying loans are accurate or that fraud is absent.

Existing commercial loan-analysis tools mean that we do not claim to have invented loan monitoring or established an unserved market. Our course contribution is a reproducible, inspectable workflow connecting source records, metric-level reconciliation, an evidence-based assistant, and human review. The user-value hypothesis is that this connection makes supported discrepancies easier to investigate; we will evaluate it on bounded tasks rather than assert unmeasured time savings.

### 2.2 Objective

Deliver a small cloud-hosted analyst application that answers:

1. How is a supported loan pool performing over the available reporting periods?
2. Which calculated metrics reconcile with corresponding reported figures?
3. What evidence should an analyst inspect when a metric does not reconcile?

The final deliverable includes data engineering, a bounded tool-calling agent, a deployed cloud architecture, and a user-facing application. The proposal includes a notebook prototype and a clearly labeled static interface; these are not substitutes for the final working system.

## 3. Project overview

### 3.1 Scope

**Core commitment:** a documented, fixed trust universe; reproducible ingestion and transformation; selected balance and delinquency metrics; per-metric reconciliation; evidence views; borrower-group analysis where fields are supported; one investigation/Q&A assistant; persistent human-review records; exports; tests, logs, and cost reporting.

Guna and Dhruvi will freeze the supported trust/period/metric matrix before proposal submission. The working candidate is the previously reported 12-trust dataset, subject to reproducible source manifests and verified field coverage. Unsupported fields and periods remain explicitly unavailable rather than receiving fabricated defaults.

**Out of core scope:** bond valuation, investment recommendations, fraud detection, loan-level identity verification, private securitizations, loss forecasting, real-time payment monitoring, unrestricted generated SQL, automatic learning from reviewer decisions, and all-market coverage.

**Optional stretch:** one filing-revision impact comparison, begun only after the core workflow passes end-to-end tests. It is not necessary for completion of the committed application. Payment transitions and peer rankings are not currently promised.

### 3.2 Stakeholders and end users

The primary user is a credit analyst monitoring supported public auto-loan trusts. A secondary user is a reviewer inspecting the evidence behind an unresolved comparison. The application supports investigation; the analyst remains responsible for interpreting results and any investment decision.

## 4. Problem statement

### 4.1 Current challenges

- Large XML files and separately formatted reports require different processing paths.
- Filing dates, actual reporting periods, and amendments can be confused.
- Similar labels may use different populations, units, and denominators.
- A passing balance check does not establish that every other metric is correct.
- Explanations without source evidence are difficult to audit.

### 4.2 Opportunity

Build a transparent workflow that publishes only eligible metrics, preserves source lineage, exposes discrepancies, and helps the user retrieve relevant evidence. Evaluate calculation correctness, investigation quality, coverage, and cost. Do not equate a higher reconciliation pass rate with higher accuracy.

## 5. Methodology

### 5.1 Data sources and volume

| Source | Contents and use |
| --- | --- |
| SEC EDGAR filing metadata | Trust identifiers, accessions, filing links, source versions, and amendments |
| ABS-EE Exhibit 102 | Asset-level XML used to reconstruct supported pool metrics |
| Relevant 10-D servicer/distribution-report exhibits | Named reported figures used for comparison; discover the exhibit rather than assume one universal layout |
| ABS-EE Exhibit 103, where available | Explanations of asset-level fields and definitions for investigation |

Prospectus ingestion is not a core commitment. Definition documents are versioned reference material, not assumed monthly inputs. Exhibit 103 may be absent; retrieval must report that limitation.

**Reported prototype scale, pending Guna's reproducibility check:** approximately 97 GB of XML, 29.7 million loan-month records, and 2.2 GB of Parquet across 12 trusts. These are not independently reproduced results of this repository. Repeated observations of the same loan are loan-month records, not distinct loans. The source-file volume and longitudinal transformations motivate streaming parsing and parallel warehouse aggregation; large volume alone does not justify adding a Spark cluster.

Every measured volume will be linked to a run manifest recording bytes, file count, row count, trust coverage, and code version. SEC requests use an identified client, a shared rate limit below the published maximum, caching, and retries with backoff.

### 5.2 Technology stack

| Layer | Proposed choice | Purpose |
| --- | --- | --- |
| Parsing | Python, streaming XML parser, HTML parser | Reuse working parsing logic and bound memory use |
| Files | Parquet and JSON | Typed analytical data and portable evidence/manifests |
| Storage | Amazon S3 | Immutable sources, processed files, definition passages, review events |
| Analytics | Amazon Athena SQL + AWS Glue Data Catalog | Query partitioned S3 Parquet; parallel aggregation and eligible metric views; no Glue ETL jobs required |
| Application | Streamlit | Filters, charts, verification, assistant, and reviews with limited frontend complexity |
| REST API | Small FastAPI service, reusing existing code only after verification | Explicit data/application boundary and rubric coverage |
| Deployment | Docker Compose on Amazon EC2 | One small application host; separately invoked batch container with resource limits |
| Agent | Bounded Python tool-calling loop with one model | Select approved tools and explain evidence |
| Model | Claude if working project access is confirmed; otherwise one documented substitute | Avoid multiple provider integrations; freeze provider/model after a smoke test |
| Validation | Pydantic and deterministic checks | Validate tool inputs, outputs, evidence references, units and values |
| CI and evaluation | pytest and GitHub Actions | Reproducible tests, build checks, controlled deployment |
| Logging | Amazon CloudWatch and usage records | Runtime, failures, queries, tokens, and costs |
| Image registry / access | Amazon ECR and IAM roles | Versioned images and scoped AWS permissions; GitHub Actions uses OIDC |
| Optional data pipeline tracking | DVC with an S3 remote | Only if versioned pipeline dependencies add value beyond the existing manifests |

AWS is the selected cloud. The baseline uses EC2 with Docker Compose for the app/API, S3 for data, and Athena with the Glue Data Catalog for SQL. Batch execution is explicitly triggered and resource-limited; it must not exhaust the application host. Cache or precompute dashboard aggregates so interactive requests do not repeatedly scan loan-level files. EC2 is not scale-to-zero: Sailokesh owns start/stop, logging, recovery and teardown documentation.

Sailokesh configures AWS infrastructure/IAM, ECR, Docker/Compose, GitHub Actions build/test/deploy, rollback and cost controls. Guna owns ingestion/transformation logic and reproducible stage commands. If DVC is adopted, Sailokesh owns its S3 remote and pipeline wiring, with stage dependencies supplied by Guna and Dhruvi. DVC is not required merely because it was used in coursework, and bulk datasets are never committed to Git.

Airflow, a separate MCP server, React, automatic known-cause learning, and Spark are not baseline dependencies. We will not include tools merely because they appeared in coursework. Libraries may change with a recorded reason; changes to core features, supported data, or validation behavior require an explicit scope decision.

### 5.3 Architecture

```mermaid
flowchart TB
    SEC[SEC EDGAR] --> JOB[Python batch container on EC2]
    JOB --> RAW[Amazon S3: sources and manifests]
    RAW --> PARSE[Streaming parsing and structural audits]
    PARSE --> PQ[Amazon S3: Parquet and definition passages]
    PQ --> BQ[Athena: parallel transforms, checks, eligible metrics]
    USER[Analyst] --> UI[Streamlit container on EC2]
    UI --> API[FastAPI container on EC2]
    API --> BQ
    API --> AGENT[Bounded investigation agent]
    AGENT <--> LLM[One LLM provider]
    AGENT --> TOOLS[Typed metric and evidence tools]
    TOOLS --> BQ
    TOOLS --> PQ
    API --> REV[Amazon S3: append-only review events]
    REV --> API
    CI[GitHub Actions via OIDC: tests, ECR build, EC2 deploy] -.-> JOB
    CI -.-> UI
    CI -.-> API
```

**Data flow diagram:**

```mermaid
flowchart TD
    A[Versioned filing manifest] --> B[Download and hash source files]
    B --> C[Parse loans, reported figures and definitions]
    C --> D[Audit schema, keys, duplicates and reporting periods]
    D --> E{Comparable sources?}
    E -- No --> H[Hold affected comparison with evidence]
    E -- Yes --> F[Calculate metrics with explicit definitions]
    F --> G[Compare each metric with its reported counterpart]
    G --> I{Metric reconciles?}
    I -- Yes --> J[Publish eligible metric and provenance]
    I -- No --> H
    J --> K[Dashboard and approved analytical tools]
    H --> L[Assistant retrieves case evidence and definitions]
    L --> M[Validate response or return insufficient evidence]
    M --> N[Analyst records a review decision]
    N --> O[Append review event; validation status unchanged]
    O -. Correction justified .-> P[Version input or calculation rule and rerun]
    P --> D
```

Proposed endpoints: `GET /trusts`, `GET /metrics`, `GET /checks/{id}`, `GET /reviews`, `POST /reviews`, and `POST /ask`. Responses carry trust, period, run/version identifiers, evidence references, and eligibility where applicable. Review writes require an identified reviewer; cloud credentials remain server-side.

### 5.4 Processing and transformation

Use batch processing over a fixed supported universe. Preserve original files with hashes and accessions. Parse XML incrementally into Parquet with explicit types; retain missing and unknown values. Match sources by actual reporting period and version, not filing month alone. Register Parquet schemas/partitions in the Glue Data Catalog and use Athena's distributed execution for large joins, groupings, and monthly aggregates.

Core logical tables are `source_manifest`, `loan_month`, `reported_metric`, `metric_definition`, `check_result`, `eligible_metric`, and `definition_passage`. Review events are append-only JSON objects with unique IDs; this is sufficient for the bounded demo, not a claim of a general transactional workflow system.

Each check records the calculated and reported values, unit, denominator/population, tolerance, rule version, source identifiers, status, and reason. Publish completed runs consistently; reruns must not duplicate observations. A failed period-alignment check holds dependent metrics. An isolated metric discrepancy does not automatically invalidate independently eligible metrics.

### 5.5 LLM integration and retrieval

One assistant handles supported questions and discrepancy investigation. It may call typed tools such as `get_trust_metrics`, `get_check_evidence`, `get_field_definition`, and `compare_periods`. It cannot execute arbitrary SQL, modify data, approve a case, or alter validation rules. Limit each request to at most four tool calls and one response-repair attempt.

Retrieve definitions first by trust, field, and document version, with text search over the small corpus. **Baseline embedding/vector pipeline: not proposed**, because exact metadata selection is sufficient for the bounded definition corpus. This is an explicit alternative, not a completed embedding pipeline. Shravya will confirm whether the rubric accepts this approach before submission; if embeddings are mandatory, document a small additional retrieval step and its evaluation rather than silently omitting the requirement.

Prompts separate source evidence from instructions and require structured observations, evidence IDs, possible explanations, missing information, and suggested next steps. Possible explanations are not confirmed causes. Known deterministic issues, such as reporting-period mismatches, use code-generated explanations.

### 5.6 Guardrails and fallbacks

- Validate inputs, lengths, supported identifiers, and requested metrics; reject requests outside scope.
- Treat document text as untrusted evidence, not executable instructions.
- Validate structured output, citation membership, units, values, and requested population/period. A number appearing in a database is not by itself proof of a correct answer.
- Apply a lightweight content/scope check; no abusive content or unsupported investment recommendations in generated answers.
- Return insufficient evidence when definitions or aligned sources are unavailable.
- On model/tool timeout or failed validation, preserve the deterministic dashboard and show an explanation-unavailable status.
- Human review records a decision separately from reconciliation. Only a corrected input or versioned rule followed by a rerun changes validation.
- Persist review records outside service memory. Do not automatically promote accepted explanations into reusable rules.

### 5.7 Evaluation and testing

| Area | Planned checks |
| --- | --- |
| ETL | Missing fields, duplicate keys, dates, types, amendments, row counts, rerun idempotency |
| Calculations | Independent small fixtures for totals, denominators, tolerances, group rates and metric eligibility |
| API and integration | Valid/invalid identifiers, held metric behavior, persistent review, complete source-to-screen case |
| Agent | Fixed cases with supported answers, wrong-period cases, missing evidence, out-of-scope questions, tool failures |
| CI | Unit tests and schema/fixture checks on pull requests; deployment only after passing checks on the agreed branch |

Initial evaluation targets, not results: all deterministic acceptance fixtures pass; zero held metrics released in integration tests; at least 90% correct supported responses on a minimum 20-case agent set; zero unsupported numerical claims on that set. Report counts and denominators, not only percentages. Score retrieval evidence, answer correctness, appropriate abstention, and citation support separately. Use manual review plus deterministic grading rather than an LLM judge alone. Freeze evaluation cases before prompt tuning and keep tuning examples separate.

Measure stage runtime, rows/second, peak memory where available, API/agent latency, query volume, tokens, and cost. Performance baselines and measured results will be published; no speedup is claimed in advance.

### 5.8 Proposal proof of concept

**Guna owns and edits the complete notebook.** Planned sequence:

1. Identify and cite a real source filing and its reporting period.
2. Parse actual source records and show a small table.
3. Audit missing values, duplicates, schema, identifiers, and row counts.
4. Calculate supported measures with explicit definitions.
5. Show a passing comparison, a numerical discrepancy, and a period mismatch using labeled synthetic fixtures where needed.
6. Export application-shaped records for the static UI and mocked agent example.

A partial loan sample must not be compared with a full trust total as if it reconciled. Use a complete trust-month for real full-pool reconciliation, or label the comparison synthetic. The notebook can consume Shravya's separately prepared example agent response; Guna remains its sole editor.

Evidence labels throughout the repository: **real source sample**, **synthetic test case**, **mock interface**, **implemented and tested**, and **planned**. Previously reported large-volume and audit results remain unverified here until linked to reproducible outputs. The static HTML is an interface prototype, not live analytics.

## 6. Project plan and timeline

| Phase | Dec 2–4 | Dec 5–8 | Dec 9–11 | Dec 12–14 | Dec 15 | Dec 16–18 |
| --- | --- | --- | --- | --- | --- | --- |
| Proposal, notebook, Codelab, video | Build/submit | | | | | |
| Data pipeline and numerical checks | Prototype | Implement | Integrate | Validate | Freeze | Defects only |
| Application, API and deployment | Static demo | Implement | Integrate | Validate | Freeze | Defects only |
| Agent, retrieval and guardrails | Design/mock | Implement | Integrate | Evaluate | Freeze | Defects only |
| Final evidence and documentation | Draft | Update | Update | Assemble | Freeze | Submit |
| Optional revision comparison | Scope only | | | Only if core passes | Freeze | No new features |

Detailed ownership, acceptance criteria, dependencies, and estimates are in [workplan.md](workplan.md).

## 7. Team responsibilities

Guna delivers the complete proposal notebook and final data pipeline. Sailokesh owns the UI integration, AWS infrastructure, Docker packaging, GitHub Actions, deployment, and optional DVC configuration. Dhruvi independently specifies and tests reconciliation and implements final numerical analytics. Shravya owns agent design/implementation, evaluation, and Codelab assembly. Everyone writes and tests their component and presents their contribution. Notebook ownership does not transfer final production ownership of all components to Guna.

## 8. Risks and mitigation

| Risk | Mitigation |
| --- | --- |
| Unsupported issuer format or inaccessible filing | Freeze a verified support matrix; cache sources; expose unavailable cases |
| Wrong period, amendment, denominator or bucket | Explicit source versions, metric definitions and independent adversarial fixtures |
| Missing histories or fields | Withhold dependent metrics; show coverage; do not impute zeros silently |
| Hallucinated explanation or wrong tool parameters | Bounded tools, schema/semantic checks, evidence citations and abstention |
| Cloud/model access fails late | Early smoke test; freeze one provider; preserve deterministic app behavior |
| Scope exceeds available time | Core-first milestones; remove stretch before reducing testing |
| Uncontrolled costs | Bounded model calls, query limits, cached results, logs and budget monitoring |
| Reviewer decision incorrectly releases data | Separate review and validation state; test that acceptance alone changes no metric eligibility |

## 9. Expected outcomes and metrics

The expected outcome is a reproducible, deployed demonstration linking supported metrics to their sources and review decisions. Report eligible and held coverage separately, correctness against independent fixtures, agent performance on the frozen set, latency, throughput, and actual cost. Do not present passing reconciliation as evidence of fraud absence or claim measured analyst time savings without a user study.

## 10. Token and cost report

For every model call record run/request ID, provider/model version, input/output and available cached tokens, latency, retries, tool calls, and estimated cost using dated pricing. Separate measured provider usage from estimates. Record failed calls where usage is available. Summarize model, Athena, storage, and hosting costs separately; cloud credits are not zero underlying cost.

Reduce prompt size with targeted evidence retrieval, concise structured responses, deterministic answers for known cases, and caching keyed by source/rule/model versions. Batch compatible data processing; do not send all loan rows to the model. Synthetic proposal responses have no inference usage and are labeled accordingly.

## 11. Conclusion

Read the Loans connects data processing, metric-specific checks, evidence retrieval, and analyst review in a bounded application. Success means correct and traceable supported outputs, useful handling of unresolved cases, and a working cloud demonstration—not the number of tools integrated or the breadth of unsupported claims.

## 12. References

- [SEC EDGAR developer resources and fair access](https://www.sec.gov/about/developer-resources)
- [SEC information for Form ABS-EE filings](https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations/information-form-abs-ee-filings)
- [Form ABS-EE](https://www.sec.gov/files/formabs-ee.pdf)
- [Amazon Athena documentation](https://docs.aws.amazon.com/athena/)
- [Amazon EC2 documentation](https://docs.aws.amazon.com/ec2/)
- [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
- Course proposal brief supplied by the instructor, released November 20, 2026.

Before submission, each owner adds exact filing URLs, library/model documentation, and any external publication actually used. Guna links the source manifests and measured prototype outputs; unsupported numerical claims must be removed or marked pending.
