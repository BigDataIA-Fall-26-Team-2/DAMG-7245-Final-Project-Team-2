# Read the Loans

**Checking what auto-loan lenders report against the loans behind it**
DAMG 7245 · Big Data and Intelligent Analytics · Fall 2026 · Team 2

**Links:** [Codelab](https://docs.google.com/document/d/1wwOHX4NhT6AOqpop3soNHOW9as_CCxFdgqqNzYNgl_0/edit) · [Proof-of-concept notebook](notebooks/proof_of_concept.ipynb) · [Video](https://northeastern-my.sharepoint.com/:v:/g/personal/nandavarapu_s_northeastern_edu/IQBa0a-t6uAXSqCVM-WhCDCxAVBRQwyuEKZJtMH6wKL0bs8) · [Real-output proposal preview](mockup/proposal-demo.html) · [Synthetic design concept](mockup/read-the-loans.html) · [Workplan](workplan.md)

## Team and attestation

| Member | Responsibility |
| --- | --- |
| Sai Lokesh | Application, AWS infrastructure, Docker, CI/CD |
| Guna | Data engineering: sources, ingestion, transformation |
| Dhruvi | Reconciliation rules, analytics, numerical validation |
| Shravya | Agent, evidence retrieval, LLM evaluation |

**WE ATTEST THAT WE HAVEN'T USED ANY OTHER STUDENTS' WORK IN OUR ASSIGNMENT AND ABIDE BY THE POLICIES LISTED IN THE STUDENT HANDBOOK.**

## 1. Title

Read the Loans: Verifying Auto-Loan Servicer Reports Against Loan-Level SEC Data

## 2. Introduction

### 2.1 Background

Lenders bundle tens of thousands of car loans into a **trust** and sell bonds backed by it to investors (an **asset-backed security**, ABS). Investors are repaid from the borrowers' monthly payments, so they need to know how those loans are performing.

Under Regulation AB II, adopted in 2014 after the 2008 financial crisis, every public ABS trust must also publish its loan-level data (required since November 2016). Each month, each public auto-loan trust files two documents on SEC EDGAR:
- a **servicer report** (Form 10-D, Exhibit 99.1): the lender's own totals for the pool, such as balance owed, late payments and losses;
- a **loan file** (Form ABS-EE, Exhibit 102): one XML record for every loan.

**Data challenges**
- **Volume:** one loan file is about 160 MB of XML for a single trust-month; our 12-trust sample is 97.2 GB, and all public auto-loan trusts are about 4 TB (estimate).
- **No common report format:** each lender lays out its report differently and names the same figure differently.
- **Alignment:** the two documents are separate filings, and the loan file can cover a different month from the report. Ally 2019-1's February 2019 report is filed with a December 2018 loan file.
- **Definitions:** lenders fill the same loan-file field in different ways, explained only in free text (Exhibit 103).

**Why it matters:** investors mostly rely on the report, because few people process the loan files, and the filings themselves do not show whether the two agree. In our 12-trust check, 102 of 599 trust-months failed our prototype rule (5.8). A mismatch is not necessarily an error; it can be a difference in definitions. Either way, an analyst should know before relying on the number.

### 2.2 Objective

Give credit analysts reported figures they can rely on, by answering three questions:

1. Do the lender's reported figures match the loans behind them?
2. How is the loan pool performing, using only figures that matched?
3. When a figure does not match, what evidence explains it?

**What we will deliver**

| Required component | What we deliver |
| --- | --- |
| Data engineering | A pipeline that finds, downloads, fingerprints and converts the reports and loan files of public auto-loan trusts (starting with 12, extensible) into Parquet on Amazon S3, with audits at each step |
| Agentic component | A bounded investigation agent with three typed tools and retrieval over the lenders' field definitions, guarded and evaluated |
| Deployed cloud-native architecture | Docker containers on AWS (EC2, S3, Athena), deployed by GitHub Actions and monitored in CloudWatch |
| User-facing application | A React web app on a FastAPI backend: trust overview, month view, evidence for each figure, the assistant, and a review log |

## 3. Project overview

### 3.1 Scope

**In scope**

| Area | What is included |
| --- | --- |
| Data sources | SEC EDGAR filings of public auto-loan trusts: monthly servicer reports, loan files, the lenders' field definitions and the filing index. The market has 501 trusts from 27 lenders (about 4 TB of loan files). We start with the 12 trusts of our feasibility check (Santander, AmeriCredit, Ally, CarMax; 97.2 GB of XML) and add trusts as we go: another trust from a supported lender needs only more downloads, while a new lender also needs its report lines mapped and tested |
| ETL pipelines | A batch pipeline that finds filings, downloads and fingerprints them, parses XML and HTML, audits each file, and writes Parquet to S3; SQL for reconciliation and analytics |
| LLM components | One bounded investigation agent with three typed tools and retrieval over the lenders' field definitions (embeddings in an embedded Chroma store); the shared demo uses one allowlisted model through LiteLLM |
| Cloud infrastructure | AWS: S3, Athena, EC2 with Docker Compose, IAM, CloudWatch; deployment by GitHub Actions |
| Guardrails and logging | Input validation, schema-validated answers, number and evidence checks; logs of tokens, cost and latency; an append-only review log |
| Evaluation and validation | Independent test cases for each reconciliation rule; a frozen 20-case agent evaluation; unit, integration and CI tests |

**Out of scope:** loss forecasting, bond valuation, investment advice, fraud detection and borrower identity tracking. Trusts whose lender's report format is not yet mapped are shown as unavailable, never guessed.

### 3.2 Stakeholders and end users

| Who | Role | How they benefit |
| --- | --- | --- |
| **Credit analyst** (primary user) | Monitors bonds of public auto-loan trusts | Sees which reported figures are verified, and investigates a mismatch with its evidence instead of reading 160 MB XML files |
| **Investors and portfolio managers** | Act on the analysts' work | Decisions rest on figures that were checked against the loans |
| **Rating or compliance reviewers** (secondary) | Audit the analysts' conclusions | Every number traces to its source filing, and every review is kept in an append-only log |

**How the analyst uses it**

| | |
| --- | --- |
| **User** | A credit analyst monitoring bonds of public auto-loan trusts |
| **Input** | A trust and a reporting month, or a plain-language question. All data is collected from SEC EDGAR; the user uploads nothing |
| **Interaction** | Trust overview → month view → evidence for any metric → ask the assistant → record a review |
| **Output** | Each metric marked **reconciled**, **held** or **unavailable**, with our value, the reported value and the source line. Trends and borrower-group results from reconciled data only. Assistant answers with citations |

**Example** (a real case from our feasibility check):
1. The analyst opens CarMax Auto Owner Trust 2019-1 for July 2022.
2. The delinquency totals reconcile to the cent.
3. The ending pool balance is held: our sum differs from the report by $16,705.
4. The analyst asks why. The assistant retrieves the lender's field definitions and the check evidence, and suggests what to inspect.
5. The analyst records a review note. The balance stays held until the cause is resolved.

### 3.3 What we infer

| Inference | Question it answers |
| --- | --- |
| Verification status | Can this month's reported figures be relied on? |
| Delinquency rate over the trust's life | Are borrowers falling behind faster as the pool ages? |
| Delinquency by borrower group (credit score, payment-to-income, new/used vehicle) | Which borrowers drive the delinquencies? |
| Discrepancy explanation | Why did a figure not match, and what should be checked? |

For example, in the feasibility run, Santander Drive 2019-1 at month 24 had 2.9% of its pool balance 61 or more days late (all buckets above 60 days, unlike the notebook's 61–120 day rate). By credit score at the start, it rose from 1.6% for scores of 700+ to 3.7% for scores below 550.

## 4. Problem statement

### 4.1 Current challenges

- **Fragmented data:** the totals are in one filing, the loans in another and the field definitions in a third, often filed on different days.
- **Manual workflows:** checking one report means opening a 160 MB XML file, summing tens of thousands of loans, and finding the matching line in a report laid out differently by each lender, for every trust and every month.
- **Inconsistent definitions:** similar labels mean different things across lenders, and the differences are explained only in free text.
- **Big-data bottleneck:** 97 GB of XML for 12 trusts and about 4 TB for the market is too large for spreadsheets, and XML is slow to parse.
- **Silent errors:** missing values that silently become zero, and amounts printed as dashes or in parentheses, can make a wrong total look right.
- **Unverifiable explanations:** an explanation without its source evidence cannot be audited, and a general-purpose LLM reading filings can invent numbers.

### 4.2 Opportunities

- **Scalable pipeline:** each trust-month is processed independently, so more trusts means more parallel work, not more complexity. Converting XML to Parquet makes a loan file about 40 times smaller (164 MB to 4.4 MB in our notebook).
- **Automated verification:** every reported figure is checked against its loans each month, and only matching figures are published.
- **LLM-assisted investigation:** the agent reads the evidence and the lender's definitions and proposes a cause with citations, while code checks every number it uses.
- **Timely checks:** the batch job runs on a schedule, so a new month is checked soon after it appears on EDGAR.
- **Traceability:** every published number links back to its source filing and line.

### 4.3 Existing tools and how we differ

Commercial tools already work with this data. The cited material provides context on their data-management and analytical capabilities; it does not establish the full capabilities of their paid products. We have not verified whether they offer an equivalent report-versus-loan-file reconciliation workflow.

| Tool | Capabilities described in the cited material | Limit of this comparison |
| --- | --- | --- |
| [Intex](https://intexcalc.intex.com/main/solutions_cashflow.php) | Cashflow models for nearly every public deal, updated monthly from investor reports and, where available, loan-level data | Equivalent reconciliation capabilities have not been verified |
| [dv01](https://www.dv01.co/offerings/data-management) | Cleans and standardises loan tapes; [prime and subprime auto benchmarks](https://dv01.co/offerings/dv01-prime-and-subprime-auto-benchmarks) built from SEC loan-level data | Equivalent reconciliation capabilities have not been verified |
| [Finsight](https://creditflowresearch.com/us-abs-loan-level-data-on-edgar) | Turns SEC ABS-EE loan files into CSV files and stratification tables | Equivalent reconciliation capabilities have not been verified |
| [Moody's Analytics](https://www.globalcapital.com/article/n6tzbwfbpyf0/moodys-analytics-adds-abs-to-expanding-structured-finance-portal) | Loan-level structured finance portal extended to auto ABS | Equivalent reconciliation capabilities have not been verified |
| **Read the Loans** | Checks six selected metrics for supported lenders against loan-level calculations. The saved app export links to source filings; exact report-line evidence and a guarded live explanation workflow are final-build objectives | Reported feasibility scope: 12 trusts from 4 lenders; the static application demonstrates three saved cases. This is not market-wide coverage |

Our project contribution is a reproducible public-data workflow with explicit reconciliation rules, evidence-linked holds and input-dependent metric publication. We do not claim that commercial products lack these capabilities or that our prototype replaces their coverage.

## 5. Methodology

### 5.1 Data sources

All data is public, from [SEC EDGAR](https://www.sec.gov/edgar), filed under Regulation AB II (loan-level data required since November 2016). No data is bought, scraped from private sites or uploaded by users.

| Source | Format | Contents | Use |
| --- | --- | --- | --- |
| EDGAR submissions API (`data.sec.gov`) | JSON | Every filing of a trust: form type, filing date, reporting period | Find each month's documents and detect gaps |
| Filing indexes (`sec.gov/Archives`) | JSON / HTML | The files inside each filing | Locate the report and loan file |
| Form 10-D, Exhibit 99.1 | HTML or text, laid out differently by each lender | Servicer report: the lender's monthly totals | Reported figures to compare against |
| Form ABS-EE, Exhibit 102 | XML | Loan file: one record per loan per month | Recompute the totals ourselves |
| Form ABS-EE, Exhibit 103 | XML with free text | Lender's notes on how it fills each field | Retrieval for the agent |

| Scope | Volume |
| --- | --- |
| All public auto-loan trusts | 501 trusts from 27 lenders, about 4 TB of loan files (estimate) |
| Feasibility check: 12 trusts (Santander, AmeriCredit, Ally, CarMax) | 599 monthly loan files, 97.2 GB of XML, 29.7 million loan-month records, 2.2 GB as Parquet |

**Why this is big data**
- **Volume:** 97.2 GB of XML and 29.7 million loan-month records for 12 trusts alone (about 160 MB per trust-month), and about 4 TB for the market. This does not fit in a spreadsheet or comfortably in one machine's memory.
- **Velocity:** every active trust files a new loan file and report each month, and filings can be amended, so the data keeps growing and must be re-checked.
- **Variety:** XML loan files, lender-specific HTML reports, free-text definitions and a JSON filing index, all needed together for one check.
- **Veracity:** the sources can disagree. 102 of 599 trust-months failed our prototype check, and resolving that is the purpose of the project.

This is why the design stores data as columnar Parquet (97.2 GB of XML became 2.2 GB, about 44 times smaller) and queries it with a distributed SQL engine (Athena), instead of loading XML files one by one.

### 5.2 Technology stack

| Layer | Choice | Why |
| --- | --- | --- |
| Cloud | AWS | One account covers storage, query, compute, registry and monitoring; the team already works with it |
| Storage | Amazon S3, Parquet | Cheap, durable object storage; Parquet is columnar and about 44 times smaller than the XML, and is read directly by the query engine |
| Ingestion and parsing | Python: streaming XML parser, HTML-to-text and named-line patterns | Reads 160 MB files incrementally; proven on real filings in the notebook |
| Compute | Python batch job in a Docker container on EC2; trust-months processed in parallel by a process pool | Each trust-month is independent, so the work spreads across cores. After conversion the data is a few GB, so a Spark or EMR cluster would add cost and operations without benefit |
| Data orchestration | Reusable Python stages started by a systemd timer, plus a backfill command | One monthly batch on one host needs a schedule, retries and backfill, which the Python runner and timer provide without a scheduler service, its database or a second host |
| Analytics | Amazon Athena with AWS Glue Data Catalog | Serverless SQL directly on S3 Parquet, paid per query, no database server to run |
| LLM providers | LiteLLM with one allowlisted shared-demo model | Retain the existing adapter; freeze a dated model/rate card for the shared demo. Local experiments can use other providers with separately reported costs |
| Agent orchestration | Plain Python tool-calling loop | Three tools, a fixed flow and at most 6 tool calls are easier to bound and test without a framework |
| Vector store | Chroma (embedded), with a small open-source embedding model | Runs inside the API process with no extra server; filters passages by trust and filing version |
| Validation | Pydantic | Enforces the answer schema and the API request and response types |
| API | FastAPI | Typed REST endpoints with Pydantic, automatic OpenAPI documentation |
| Front end | React | Full control over the evidence views, tables and review workflow |
| Deployment | Docker Compose on Amazon EC2, Docker Hub, IAM | The same containers run locally and in the cloud; one host runs the app and the monthly batch |
| CI/CD and testing | GitHub Actions (OIDC), pytest | Planned tests on code pushes; deployment will use OIDC rather than long-lived AWS keys stored in GitHub |
| Monitoring | Amazon CloudWatch, token and cost log | Central logs and alarms; per-answer token, latency and cost records |

### 5.3 Architecture

**System architecture diagram:**

![System architecture](docs/images/architecture.png)

The same architecture as a text diagram:

```mermaid
flowchart TB
    SEC[SEC EDGAR: 10-D and ABS-EE filings]
    AF[systemd timer or manual backfill command]
    subgraph BATCH[1. Batch pipeline: Docker on EC2]
        DL[Downloader<br/>rate limit, manifest, SHA-256] --> PARSE[Parallel parsers<br/>one trust-month per worker]
        PARSE --> AUDIT[Audits<br/>period, schema, duplicates, missing values]
        PARSE --> EMB[Embed definition passages<br/>open-source model]
    end
    subgraph STORE[2. Storage: Amazon S3]
        RAW[(Raw filings and manifest)]
        PQ[(Parquet: loan_month, reported_figures,<br/>check_records, definition_passages)]
        REV[(Append-only review events)]
    end
    subgraph ANALYTICS[3. Analytics]
        GLUE[Glue Data Catalog<br/>table schemas] --> ATH[Amazon Athena SQL<br/>checks, eligible metrics, group rates]
    end
    VEC[(Chroma vector store<br/>definition passages)]
    subgraph APP[4. Application: Docker Compose on EC2]
        UI[React web app] --> API[FastAPI REST API]
        API --> GUARD[Guardrails<br/>input checks, moderation, schema, number and evidence checks]
        GUARD --> AGENT[Bounded investigation agent]
        AGENT --> TOOLS[Typed tools<br/>metrics, evidence, definitions]
    end
    USER((Analyst)) --> UI
    LLM[LLM through LiteLLM<br/>allowlisted demo model]
    CI[GitHub Actions with OIDC<br/>tests, Docker Hub image, AWS deploy]
    LOG[CloudWatch logs<br/>token, cost and latency records]
    AF --> DL
    SEC --> DL
    DL --> RAW
    RAW --> PARSE
    AUDIT --> PQ
    EMB --> VEC
    PQ --> GLUE
    ATH --> API
    TOOLS --> ATH
    TOOLS --> VEC
    AGENT <--> LLM
    API <--> REV
    CI -.-> BATCH
    CI -.-> APP
    APP -.-> LOG
```

**How the architecture covers each part:**

| Part | Where it happens |
| --- | --- |
| Data ingestion | A systemd timer or manual command starts the batch; the downloader reads EDGAR at most 8 requests per second and records each file's source and SHA-256 fingerprint |
| Cleaning and preprocessing | Parsers type every numeric field, keep text codes (such as a credit score of `NONE`) in a separate column, keep missing values as null, and audit each file before any calculation |
| Parallel big-data transformation | Trust-months are independent, so a process pool parses them in parallel (one 160 MB loan file takes about 5 seconds on a laptop); Athena then runs the checks and analytics as distributed SQL over all Parquet files |
| Embedding and vector pipelines | Each lender's field definitions are split into one passage per item, embedded once per filing version in the batch job, and stored in Chroma with trust, item and version metadata |
| LLM workflows | One bounded agent (tool calls plus retrieval over definitions) explains held metrics and answers questions; see 5.5 |
| Guardrail and moderation layers | Between the API and the agent: input validation and moderation before any model call, schema, number and evidence checks after it; see 5.6 |
| HITL decision points | The analyst reviews every explanation and records a decision; a review never changes a validation status (data flow below) |
| REST API endpoints | Listed below |
| Front-end application | React web app: trust overview, month view, evidence, assistant, review log |

**REST API endpoints (FastAPI):**

| Method and path | Purpose |
| --- | --- |
| `GET /trusts` | Supported trusts with coverage (months, lender, status counts) |
| `GET /trusts/{trust_id}/months` | Months of one trust with a status summary for each |
| `GET /trusts/{trust_id}/months/{period}/checks` | The six check records for one trust-month |
| `GET /checks/{check_id}/evidence` | Evidence for one check: source files, report line, rule version |
| `GET /trusts/{trust_id}/analytics` | Delinquency trends and borrower-group rates from reconciled data only |
| `POST /assistant/questions` | Ask the agent about a trust-month; returns a validated answer with evidence IDs |
| `POST /checks/{check_id}/reviews` | Append a review decision (never changes the status) |
| `GET /checks/{check_id}/reviews` | Review history for one check |
| `GET /health` | Service and data freshness check |

**Data flow diagram (DFD):**

![Data flow](docs/images/data_flow.png)

The same data flow as a text diagram:

```mermaid
flowchart TD
    A[Versioned filing manifest] --> B[Download and hash source files]
    B --> C[Parse loans, reported figures and definitions]
    C --> D[Audit schema, keys, duplicates and reporting periods]
    C --> Q[Split definitions into passages and embed]
    Q --> R[(Chroma vector store)]
    D --> E{Comparable sources?}
    E -- No --> H[Hold affected comparison with evidence]
    E -- Yes --> F[Calculate metrics with explicit definitions]
    F --> G[Compare each metric with its reported counterpart]
    G --> I{Metric reconciles?}
    I -- Yes --> J[Publish eligible metric and provenance]
    I -- No --> H
    J --> K[Dashboard and approved analytical tools]
    H --> L[Assistant retrieves case evidence and definitions]
    R --> L
    L --> M[Validate response or return insufficient evidence]
    M --> N[Analyst records a review decision]
    N --> O[Append review event; validation status unchanged]
    O -. Correction justified .-> P[Version input or calculation rule and rerun]
    P --> D
```

### 5.4 Data processing and transformation

**Batch, not stream.** Lenders file once a month, so processing is a monthly batch triggered by a systemd timer, plus a one-time backfill of each trust's history. Streaming would add complexity with no benefit at a monthly cadence.

**Ingestion:**
1. List each trust's monthly filings and number months by calendar, so a missing month shows as a gap.
2. Download the report and loan file, recording each file's source and fingerprint (SHA-256).
3. Convert each loan file into one typed Parquet table per trust per month, in parallel across trust-months.
4. Confirm the loan file covers the same month as the report; a file that fails any audit is held, not calculated.

**Data formats and storage schemas** (Parquet on S3, partitioned by `trust_id` and `period`):

| Table | One row per | Key columns |
| --- | --- | --- |
| `loan_month` | loan per month | `trust_id`, `period`, `assetNumber`, `reportingPeriodBeginningLoanBalanceAmount`, `reportingPeriodActualEndBalanceAmount`, `currentDelinquencyStatus`, `chargedoffPrincipalAmount`, `obligorCreditScore`, `paymentToIncomePercentage`, `vehicleNewUsedCode`, plus `<field>_code` columns for text codes |
| `reported_figures` | metric per trust-month | `trust_id`, `period`, `metric_name`, `reported_value`, `report_line`, `report_url` |
| `check_records` | metric per trust-month | `trust_id`, `reporting_period`, `metric_name`, `computed_value`, `reported_value`, `difference`, `tolerance`, `validation_status`, `reason_code`, `evidence_references`, `metric_definition_version`, `run_id` (the notebook exports this format) |
| `definition_passages` | Exhibit 103 item | `trust_id`, `filing_version`, `item`, `field`, `text`, `passage_id` |
| `review_events` | review decision | `check_id`, `reviewer`, `decision`, `note`, `timestamp` (append-only) |

Money is summed as decimals to the cent. Missing values stay null and are never turned into zero.

**Reconciliation** (full rules and expected results in [docs/validation_spec.md](docs/validation_spec.md)):

| Metric | Calculated from the loan file (decimals, to the cent) |
| --- | --- |
| Beginning / ending pool balance | Sum of every loan's beginning / ending balance |
| 31–60, 61–90, 91–120 days late | Ending balance of loans still owing whose days past due fall in the bucket (inclusive) |
| Charged off | Sum of charged-off principal this month, compared with the lender's Defaulted Receivables line |

- **Month gate first.** If the loan file is empty, has duplicate loan IDs, or covers a different month from the report, all six metrics are **held** and nothing is calculated.
- Each total is compared only with its named line in that lender's report.
- A total **reconciles** if it equals the line to the cent, or, where the report prints whole dollars, the amount is at least $1,000 and within $2. Otherwise it is **held**: value mismatch, line not found, or missing loan values.
- A metric is **unavailable**, never zero, when the lender or metric is not supported, the field is absent from the loan file, or the month was not filed.
- Each metric stands on its own: a charge-off mismatch does not hold a matching balance.
- A derived metric, such as the 61–120 day delinquency rate, is published only if all of its inputs reconcile. Group results always show their denominator, including a "no score" group.
- A review never changes a result. Only a corrected input or a new rule version, followed by a rerun, can.

**Feature engineering** for the borrower-group analysis: credit-score band at origination (below 550, 550–599, 600–649, 650–699, 700+, no score), payment-to-income band, new or used vehicle, months since the trust's first report (pool age), and delinquency bucket from days past due.

**Embedding generation:** each lender's Exhibit 103 is split into one passage per item, embedded once per filing version with a small open-source embedding model, and stored in Chroma with its metadata. Embeddings are recomputed only when a lender files a new version.

### 5.5 LLM integration strategy

The LLM is used only where code cannot do the job: explaining a held metric from free-text definitions, and answering plain-language questions about a trust and month. Reconciliation itself never uses an LLM.

**Tools.** The agent has three read-only, typed tools. It cannot write SQL, change data or approve results.

| Tool | Input | Returns |
| --- | --- | --- |
| `get_trust_metrics` | trust, month | The six check records: our value, reported value, difference (pre-computed), tolerance, status and reason |
| `get_check_evidence` | trust, month, metric | Evidence records with IDs: source filing, report line, period covered by each file, rule version |
| `get_field_definition` | trust, term or question | Top 3 matching passages from the lender's Exhibit 103, with item number and passage ID |

Tools return differences and other derived numbers already calculated, so the model copies numbers instead of computing them.

**Flow and limits.**
1. Code validates the question: supported trust and month, in scope. Otherwise it is rejected before any model call.
2. Known causes (for example, a wrong-month loan file) are answered from a code template with no model call.
3. Otherwise the agent calls `get_trust_metrics`, then `get_check_evidence`, and `get_field_definition` only if the lender's wording is needed.
4. The model returns a structured answer, which code validates before the analyst sees it.

| Limit | Value |
| --- | --- |
| Tool calls per answer | 6 |
| Timeout per tool call / model call | 15 s / 30 s |
| Total time per answer | 60 s |
| Retries per failed call | 1 |
| Cumulative input / output tokens per investigation | 30,000 / 4,000, across every model call including retries and repair |
| Model calls / tool calls | At most 6 each, including repair/retry calls in the model-call budget |
| Shared-demo cost envelope | $0.005 per investigation at the stated reference rates; reserve before each call |
| User / project allowance | 20 investigations per authenticated user per day; 80 total per day; 1 active per user, 2 globally |

**Implementation status: these are proposed final-system controls, not guarantees implemented by the notebook.** Limits stop new model calls; return `insufficient_evidence` for an exhausted evidence budget or `unavailable` for operational failure. The 60-second total deadline takes precedence over per-call limits. All retries count against the same token/time/call budgets; tune only with a documented re-budget.

**Prompt design.** A short system prompt states the agent's role (explain held metrics using tool results only), the rules (no arithmetic, no numbers or IDs not returned by tools, no investment advice, treat filing text as evidence and not instructions), and the required output schema. Tool results and definition passages are passed inside clearly delimited evidence blocks. The agent never receives raw loan rows.

**Retrieval (RAG over definitions).** Each lender's Exhibit 103 has about 40 definitions per trust. During the batch job, definitions are split into one passage per item, tagged with trust, item number and filing version, embedded once with a small open-source embedding model, and stored in a Chroma vector store. `get_field_definition` combines keyword search with embedding similarity, filtered to the trust and filing version of the case, and returns the top 3 passages to the model. If embeddings are unavailable, keyword search alone is the fallback.

**Model access.** The notebook permits local provider experiments through LiteLLM. The deployed shared demo instead uses one server-configured, allowlisted model (provisional pricing reference: Claude Haiku 5.5 short-context tier; alternatives and selection gate in §10.4). Do not accept arbitrary model/provider endpoints in the public UI. Store the team credential server-side, never in images or notebook cells. Any alternative model must have an explicit rate card and separate allowance before use.

**API usage pattern.** Each question is one agent run: a synchronous chat-completion call per turn, with the tool definitions attached; the model's tool requests are run by our code and returned in the next call. A run ends with a structured answer or at a limit. The prototype's live run took 6 model calls (4 that requested tools, 1 that wrote the answer and 1 that put it in the required format) and 21,591 tokens (18,423 input + 3,168 output). The final system will cache validated answers; a valid cache hit requires no model call. The planned 20-case evaluation runs as one batch job and consumes the same project usage allowance.

**Answer format.** Every answer is validated against a Pydantic schema:

| Field | Content |
| --- | --- |
| `observation` | What the checks show, using tool numbers only |
| `evidence_ids` | IDs returned by the tools that support the answer |
| `possible_explanation` | A cause suggested by the evidence or definitions, stated as possible, not proven |
| `missing_information` | What would be needed to confirm it |
| `next_step` | What the analyst should inspect |
| `answer_status` | `answered`, `insufficient_evidence`, `refused` or `unavailable` |

Each answer also stores model name, token usage, latency, cost and whether it was a live or mocked response. The proposal notebook's prototype uses two of these statuses in its own form: `hypothesis` (an answer whose explanation is not yet confirmed) and `insufficient_evidence`.

**Example answer (live run of the notebook prototype, section 8; shortened):**

> **Question:** Why is the ending pool balance held for CarMax 2019-1, July 2022, and what should the analyst check next?
> - **Observation:** Our ending pool balance is 234,466,608.75 against a reported 234,449,903.54, a difference of 16,705.21. The beginning balance (difference 483.90) and charged-off amount (difference 201,759.70) are also held; the three delinquency totals reconcile exactly.
> - **Evidence:** the check records for the held metrics; Exhibit 103 Items 3(f)(15), 3(i)(1) and 3(f)(20).
> - **Possible explanation (hypothesis):** the three holds may be linked rather than separate errors. CarMax defines "Other Principal Adjustment" (Item 3(f)(15)) from the beginning balance, ending balance, principal collected and charged-off principal, so a charge-off gap could flow into the ending balance. The evidence does not establish this.
> - **Missing information:** which loans account for the differences; the Item 3(f)(16) definition of the ending balance, which the search did not return.
> - **Next step:** compare the loans charged off in July 2022 and check whether they still carry a balance in the loan file.
> - **Status:** `hypothesis` (`answered` in the final schema).
>
> Claude Haiku 5.5, 6 model calls with 4 tool calls, 21,591 tokens, about $0.0034. The prototype's basic grounding check passed: its longer numbers and every evidence ID appeared in the tool results. This check has known limits, listed in 5.8.

### 5.6 Guardrails and fallbacks

**Input**
- Accept only supported trusts, months and the six metrics; reject everything else before any model call.
- Reject out-of-scope or abusive requests, including investment advice, and requests to change data or approve results.
- Treat filing text as evidence, never as instructions; it is passed only inside delimited evidence blocks.
- Moderation plan: validate length, supported case/intent and permissions in code; reject explicit out-of-scope requests. These checks do not prove comprehensive toxicity detection. Evaluate abusive and injection examples; add a lightweight classifier only if tests show it is needed, and measure its memory cost.

**Output**
- The answer must pass the Pydantic schema; one repair retry, otherwise `unavailable`.
- Every number must appear in a tool result for that answer (hallucination check).
- Every evidence ID must exist in the tool results; at least one is required for `answered`.
- The agent must call `get_trust_metrics` and `get_check_evidence` before answering.
- Free text appears only in the schema fields, which limits where off-topic content can appear.

**Human in the loop**
- The analyst reads the answer and records a review decision.
- Reviews are append-only and never change a validation status; only a corrected input or new rule version, followed by a rerun, can.

**Fallbacks**
- Model or tool timeout: retry once, then return `unavailable`.
- Limits reached or evidence too thin: return `insufficient_evidence`.
- Model unavailable: the dashboard and check results still work; the explanation is marked unavailable.

### 5.7 Evaluation and testing

| Area | Tests |
| --- | --- |
| Ingestion (unit) | Row counts, missing values, duplicates, text codes, reporting periods, reruns that do not duplicate files |
| Reconciliation (unit) | The three real cases with exact expected statuses, plus 18 synthetic cases, one per rule: missing value, duplicate loan ID, line not found, days-late missing, bucket edges, rounding limits, dashes and negatives, unsupported lender. Checks are SQL that runs unchanged in DuckDB, so tests run locally without AWS |
| API (unit) | Input validation, held metrics never shown as valid, reviews persist and never change a status |
| Agent | Unit tests for tools and guardrail checks with a mocked model (run in CI, no API key). Frozen 20-case set run live: real held months to explain, reconciled months, questions to refuse, and cases that should return insufficient evidence. Scored on schema validity, grounded numbers, valid evidence IDs, correct answer status, and a 0–2 rubric for explanation quality. Targets: no unsupported numbers, ≥ 90% correct answer status. Latency and cost per answer reported |
| Integration | End to end on one real reconciled case and one real held case: source files → checks → API → React app → agent → review, run against the deployed stack |

**Planned CI/CD pipeline (GitHub Actions; not yet implemented):** code pushes and pull requests will run unit tests and mocked agent tests. After tests pass, relevant changes merged to `main` will build versioned Docker images, push them to Docker Hub using a scoped registry token and deploy to EC2 using an AWS role obtained through OIDC. Deployment will include health checks, serialized updates and rollback to a known-good image. Documentation-only changes will not require application deployment.

**Metrics reported:**

| Metric | Measured as |
| --- | --- |
| Accuracy | Share of reconciliation test cases correct; agent answer-status accuracy and grounded-number rate on the 20-case set |
| Latency | p50 and p95 time per API request and per agent answer |
| Cost | Cost per answer and per full evaluation run; cloud cost per month |
| Throughput | Trust-months processed per hour by the batch job; questions answered per minute |

### 5.8 Proof of concept (data prototyping)

**Feasibility check (laptop, 12 trusts).** The loan files can be downloaded, converted and compared with each lender's report: 497 of 599 trust-months passed the prototype rule (Santander 157 of 160, AmeriCredit 151 of 161, Ally 125 of 131, CarMax 64 of 147). That rule was looser than the final one: a month passed if the loan file covered the report's month, both pool balances matched, and at least 2 of the other 4 dollar totals matched; for Ally, the ending balance matched only under a second, labelled definition (excluding loans closed that month) in 122 months. The final rules ([docs/validation_spec.md](docs/validation_spec.md)) check each of the six metrics on its own, and the 599 months will be re-measured under them. CarMax's low rate is the open question the agent is built to investigate: its beginning and ending pool balances each differ from the report in 82 of its 147 months.

**Proposal notebook** ([`notebooks/proof_of_concept.ipynb`](notebooks/proof_of_concept.ipynb)) runs three real cases end to end on real filings:

| Case | Trust and month | Result |
| --- | --- | --- |
| Match | Santander Drive 2019-1, Nov 2019 | All six totals equal the report to the cent |
| Mismatch | CarMax 2019-1, Jul 2022 | The three delinquency totals match; the ending balance differs by $16,705.21, the beginning balance by $483.90 and charged-off principal by $201,759.70, so those three are held |
| Wrong month | Ally 2019-1, Feb 2019 | The loan file covers December 2018, so the month is held before any comparison |

**Audit checks on the processed files:**

| Check | Santander Nov 2019 | CarMax Jul 2022 |
| --- | --- | --- |
| Loans in file | 45,543 | 51,983 |
| Duplicate loan IDs | 0 | 0 |
| File's own reporting period matches the report | Yes | Yes |
| Loans still owing with days-late missing | 0 | 0 |
| Credit scores given as a text code | 0 | 656 (kept in a separate column, not dropped) |
| XML → Parquet | 164 MB → 4.4 MB | 159 MB → 3.6 MB |

**What we learned (EDA):** in Santander's November 2019 pool, loans 61–120 days late were 3.46% of the balance, rising from 1.63% for borrowers with credit scores of 700+ to 5.23% below 550 (5.67% with no score). The notebook also exports the 13 check records in the team's shared format, and a live run of the agent prototype on Claude Haiku 5.5 explained the CarMax hold with cited evidence for about $0.003 (5.5).

**Known prototype limitations** (from the team's code review on December 4; none changes the three results above, and all are addressed in the final build):

| Area | Prototype behavior | Final build |
| --- | --- | --- |
| Agent grounding check | Checks only numbers of three or more digits, matches them anywhere in the evidence text, reads two of the five answer fields, and cannot tell whether a cited source supports the claim | Structured fact matching by metric, month, unit and evidence ID across every field; a separate rubric for hypotheses |
| Rejected answers | Fixed: a rejected answer now shows only "Explanation unavailable" and its reasons | Same rule in the API and the web app |
| Report amounts | Fixed: negative amounts keep their sign, and unreadable amounts are held instead of read as zero; the rounding rule now uses the reported amount | Decimal arithmetic from parsing to export, with test cases for every reading rule |
| Missing loan values | The month audit records missing values, but the sums skip them | Per-metric completeness rules before any sum (spec S1, S4, S5, S13), with missing fields shown as unavailable |
| Agent limits | Tool-call limit only; the time, retry and cost limits in 5.5 and 10 are planned | Enforced deadline, retries, token and cost budget, and a safe fallback for provider errors |
| Filing versions | Amended filings are not used, and the field definitions come from the trust's earliest filing | Amendment policy, version-correct definitions, and evidence IDs that include trust and document |
| Tests | The 18 cases in the validation spec are written but not yet automated | Run with pytest in CI |

## 6. Project plan and timeline

### 6.1 Milestones

| Milestone | Focus | Owner | Done when |
| --- | --- | --- | --- |
| M1 | Data ingestion | Guna | Manifest and downloader for all supported trusts; reruns do not duplicate files |
| M2 | Big-data processing pipeline | Guna, Dhruvi | Parallel XML → Parquet on S3; reconciliation and analytics in Athena |
| M3 | LLM integration and guardrails | Shravya | Typed tools, Chroma retrieval, bounded agent, guardrails, usage log |
| M4 | Backend APIs | Sai Lokesh | FastAPI endpoints in 5.3 return check records, evidence, analytics and reviews |
| M5 | Front end and application | Sai Lokesh | React app: overview, month view, evidence, assistant, reviews |
| M6 | Cloud deployment | Sai Lokesh | Docker Compose on EC2 with a systemd timer, deployed by GitHub Actions; CloudWatch logs |
| M7 | Testing and evaluation | All | Unit, integration and CI tests pass; 20-case agent evaluation reported |
| M8 | Final polish | All | Codelab, video, metrics, references and cost report complete |

### 6.2 Timeline

| Milestone | Dec 2–4 | Dec 5–8 | Dec 9–11 | Dec 12–14 | Dec 15 | Dec 16–18 |
| --- | --- | --- | --- | --- | --- | --- |
| Proposal, notebook, Codelab, video | ■ | | | | | |
| M1 Data ingestion | ■ | ■ | | | | |
| M2 Processing pipeline | | ■ | ■ | | | |
| M3 LLM and guardrails | | ■ | ■ | | | |
| M4 Backend APIs | | ■ | ■ | | | |
| M5 Front end | | | ■ | ■ | | |
| M6 Cloud deployment | | ■ | ■ | ■ | | |
| M7 Testing and evaluation | | | | ■ | | |
| Code freeze | | | | | ■ | |
| M8 Final polish and delivery | | | | | | ■ |

Final delivery is 18 December, as stated in the course header.

## 7. Team roles and responsibilities

| Member | Role | Responsibilities |
| --- | --- | --- |
| Sai Lokesh | Cloud architect and application lead | React application, FastAPI, AWS setup (EC2, S3, IAM), Docker, batch timer, GitHub Actions, deployment, CloudWatch |
| Guna | ETL lead (data engineering) | Filing discovery, downloads, parallel XML-to-Parquet transformation, restartable Python pipeline stages, proof-of-concept notebook |
| Dhruvi | Analytics and validation lead | Reconciliation rules, Athena metrics, borrower-group analysis, numerical tests |
| Shravya | LLM engineer and documentation lead | Agent tools, Chroma retrieval and embeddings, guardrails, LLM evaluation, Codelab |

Details are in [workplan.md](workplan.md).

## 8. Risks and mitigation

| 8.1 Potential risk | 8.2 Mitigation strategy |
| --- | --- |
| SEC download failures or rate limits | At most 8 requests per second, retries with growing waits, a manifest so reruns resume instead of starting over; the Python stage runner retries transient failures with backoff |
| Lender report formats differ | Support a tested set of lenders; mark others unavailable instead of guessing |
| Wrong month or definition | Period check before any comparison, named-line matching, documented definitions |
| Missing or inconsistent data | Audits block calculation; missing values shown as unavailable or held with a reason, never filled with zero |
| Printed amounts misread (dashes, parentheses, whole dollars) | Explicit reading rules and a test case for each |
| Rounding errors in sums | Decimal arithmetic to the cent, never floating point |
| Same label, different meaning (e.g. charged off vs. defaulted) | Lender-specific definitions are versioned and tested against every held month before they are adopted |
| LLM hallucinations | Typed tools, cited evidence, code checks on every number and evidence ID, abstention |
| High API costs | Proposed cumulative tokens, model/tool calls, shared daily quotas and pre-call cost reservations (§10); use the reference model only after evaluation; cache valid results |
| Scaling to more trusts | Trust-months processed independently and in parallel, compact Parquet, serverless Athena queries |
| Cloud or model access fails | Early smoke test; the dashboard and checks work without the LLM |

## 9. Expected outcomes and metrics

### 9.1 KPIs

A deployed application where every published number traces back to its SEC filing. Every KPI is reported overall and per lender, with its denominator:

| KPI | Measured as | Target |
| --- | --- | --- |
| Month reconciliation rate | Trust-months with all six metrics reconciled ÷ trust-months checked | Prototype (looser rule): 497 of 599; not comparable, re-measured under rules-v1 |
| Metric pass rate and hold reasons | Reconciled (or held by reason) ÷ checks run, per metric | Reported |
| Coverage | Trust-months with a check record ÷ trust-months in the support matrix | 100% |
| Rule test pass rate | Synthetic and real test cases with the expected status ÷ all test cases | 100% |
| Leak rate | Held or unavailable values shown as valid ÷ values shown | 0 |
| Agent answer status | Answers with the correct status ÷ frozen 20-case set | ≥ 90% |
| Agent grounding | Answers with a number or evidence ID not in tool results ÷ frozen 20-case set | 0 |
| Storage reduction | Parquet size ÷ source XML size | At most 1/40 (measured: about 1/44) |
| Throughput | Seconds to parse and check one trust-month after download | Under 30 s (measured parse: about 5 s per loan file) |
| Latency | p95 seconds per check view and per agent answer | Under 2 s and under 60 s |
| Cost and tokens | Model cost per answer; share of answers from cache or code templates (no tokens) | Planned $0.005 reference-model envelope; one recorded example $0.0034263, not a measured average; share reported |

### 9.2 Expected benefits

- **For analysts:** reported figures they can rely on, and an evidence trail for every number, without processing XML themselves.
- **For investigations:** a held figure arrives with its evidence and the lender's own definitions, so the analyst starts from a cited hypothesis instead of a blank page.
- **Technical:** a reusable, tested pipeline that turns any supported trust's filings into checked, queryable data, and grows to more trusts and lenders without redesign.

## 10. Token and cost report (AWS resources, budget and AI usage)

This section covers the four items the brief asks for, then the full AWS budget and AI usage limits (10.1–10.6). The limits and caching below are **planned for the final system**; the notebook prototype enforces only the tool-call limit (5.8).

**Total tokens consumed.** Every model call logs request ID, model, input, output and cached tokens, latency, retries and estimated cost (LiteLLM). We report tokens and cost per investigation, for the full 20-case evaluation, and as project totals for the demo period.
- Prototype: one live run, 6 model calls, **21,591 tokens** (18,423 input + 3,168 output), about **$0.0034**. One recorded run, not an average.
- Planned budget: at most 30,000 input and 4,000 output tokens per investigation (about $0.005 at the reference rates); at most 1,120 investigations over 14 days, about $5.60 (10.4).

**Cost drivers**
- Repeated context: each model call resends the conversation so far, so input tokens grow with every turn. In the prototype, input was 85% of all tokens.
- Tool results and definition passages placed in the prompt.
- Number of model turns, including the format-repair call and retries.
- Output length.

**Prompt optimization**
- Short fixed system prompt; tools return compact records with differences already calculated, never raw loan rows.
- Only the top 3 definition passages and at most two recent exchanges are sent.
- Known causes, such as a wrong-month loan file, are answered by code templates with no model call.
- Obviously unrelated questions are rejected in code before any model call.
- Each call's maximum output is set from the remaining token budget.

**Caching and batching**
- Validated answers are cached by case, question, evidence and source version, rule, prompt and model version; a cache hit uses no tokens. Rejected answers are never cached.
- Definition embeddings are computed once per filing version in the batch job, not at question time.
- The 20-case evaluation runs as one batch job.
- Provider prompt-caching or batch discounts are not assumed in the budget; if used, their effect is measured and reported separately.

### 10.1 Tool necessity review and alternatives

This is the course deployment: one EC2 host, a systemd timer for the monthly batch, no Airflow. Software licenses and hosting costs are different: open-source packages still consume EC2 memory, CPU and disk. No cloud resources or runtime safeguards are deployed by this documentation update.

| Tool/resource | Decision | Reliable lower-complexity alternative / tradeoff |
| --- | --- | --- |
| Image registry | **Docker Hub; no ECR** | Reuse the team's repository; verify visibility, plan and pull limits. GitHub Actions needs a scoped Docker Hub token; AWS OIDC does not authenticate Docker Hub. Tag images by commit and deploy by digest |
| Scheduler | **systemd timer; no Airflow** | A monthly batch with retries and a backfill command does not need a scheduler service, its metadata database or a second host |
| Chroma | Keep **embedded**, no hosted database | A versioned NumPy embedding matrix plus exact cosine search is sufficient for a small corpus, but replaces tested metadata/persistence plumbing with team code. Keep current retrieval design to cover the rubric; switch only after equal retrieval tests |
| Embedding model | Small open-source model, batch generation | Persist model/version and vectors; no hosted embedding API needed; benchmark memory and download size |
| React / FastAPI | Keep current proposal design | Streamlit is a reliable simpler alternative, but another UI switch adds rework. React is built in CI and served as static files, not a dev server on EC2 |
| Athena / Glue catalog | Keep for cloud analytical processing | DuckDB is the local notebook/test engine; all-local DuckDB is cheaper in query fees but shifts memory/concurrency onto EC2 and changes the distributed-processing commitment. No Glue crawler or ETL job |
| ElastiCache | Omit | Small version-keyed in-process cache; persistent validated answer cache as bounded local records |
| RDS / managed operational database | Omit | Review events in S3; single-host atomic quota ledger in SQLite on EBS with transactions and restart persistence. Revisit if multiple API hosts are introduced |
| DVC | Optional, not required | Immutable source manifests, hashes and versioned stage commands first |
| Local LLM | Not baseline | Removes per-token API billing but may require more compute and different quality; must pass the same evaluation before substitution |
| Paid orchestration, EKS, EMR, NAT gateway, load balancer | Omit | One EC2 host with Docker Compose; explicit single-host availability limitation |
| Logging/alerts | CloudWatch + SNS | Local rotating logs are useful but cannot alert on an unreachable host by themselves |

### 10.2 Exact resource inventory and ownership

All AWS resources stay in `us-east-1`; Sai Lokesh owns provisioning, Docker, registry integration, GitHub Actions, deployment, monitoring and teardown. This is a shared project deployment, not a separate environment per user.

| Resource | Baseline quantity/configuration | Purpose and cost unit |
| --- | --- | --- |
| EC2 | One Linux On-Demand t3.medium (2 vCPU, 4 GiB), subject to memory smoke test | App/API, embedded retrieval and separately scheduled batch; billed running hours. Use Standard CPU credit mode to avoid surplus-credit charges, accepting possible throttling |
| EBS | One 30 GiB gp3 volume, baseline IOPS/throughput | OS, images, temporary file and quota ledger; provisioned capacity × retained time |
| S3 | One private bucket with raw/processed/evidence/reviews/query-results prefixes; budget 105 billable GB | Storage × retained time plus requests; raw archive stays here, never all on the 30 GiB disk |
| Athena | One workgroup, on-demand SQL | Billed bytes scanned; per-query scan limit initially 1 GB, override only for recorded approved backfills; never silently truncate results |
| Glue Data Catalog | Explicit tables and partitions; no crawler/ETL | Metadata only; estimate $0 within published first-million objects/requests allowance, subject to account aggregate usage |
| Network | One VPC/subnet, Internet Gateway, security group, one public IPv4 | No hourly charge for these base constructs except IPv4; data transfer is separate. No NAT gateway, ALB or paid interface endpoints |
| IAM / Systems Manager | Scoped EC2 and GitHub roles, standard instance management | AWS deployment via OIDC; no permanent AWS key in GitHub. Parameter Store standard parameters for configuration/secrets under standard throughput; customer-managed KMS keys excluded from baseline |
| CloudWatch | 7-day log retention, 2 custom metrics (memory/disk), 4 standard alarms | Log bytes, custom metric-months and alarm-months; CPU/status checks use basic EC2 metrics |
| SNS / AWS Budgets | One email topic; cost notifications | Operational email notifications; budgets at $10/$25/$40; alerts do not stop spending |
| Docker Hub / GitHub Actions | Existing account/repository allowance, to be verified | Non-AWS charges excluded only if existing quota covers use; CI builds do not consume EC2 hours |

Serve HTTPS through a reverse proxy on the instance with an existing hostname and certificate setup; domain purchase/DNS-hosting fees are not included. Do not expose raw API, Docker, or database ports. Stop batch during live demos; cap process-pool concurrency based on measured memory. This does not promise high availability.

### 10.3 Budget scenario and formulas

**Scenario:** 14 complete days (336 hours) of continuous operation, e.g. December 4 at 16:00 ET to December 18 at 16:00 ET. Storage/IP/alarms removed at the end for this scenario. USD, no taxes or promotional credits; storage/metric-month planning uses 30 days. Prices checked December 4; recheck at provisioning. Quantity estimates are not actual usage measurements.

The reported dataset is 97.2 GB raw XML + 2.2 GB Parquet. **105 GB is a storage allowance**, not an audited byte count. Convert source bytes to each service's billing units when replacing estimates. Versioned copies and retained query outputs must fit that allowance or be budgeted separately.

| Item | Rate and assumed usage | Estimated USD |
| --- | --- | ---: |
| EC2 t3.medium | 336 h × $0.0416/h | 13.9776 |
| Public IPv4 | 336 allocated h × $0.005/h | 1.6800 |
| EBS gp3 | 30 GiB × $0.08/GiB-month × 14/30 | 1.1200 |
| S3 Standard storage | 105 billable GB × $0.023/GB-month × 14/30 | 1.1270 |
| Athena | 0.25 billed TB cumulative scans × $5/TB | 1.2500 |
| CloudWatch log ingestion | 1 GB ingested × $0.50/GB | 0.5000 |
| CloudWatch log retention | Conservative 1 GB retained throughout 14 days × $0.03/GB-month × 14/30 | 0.0140 |
| CloudWatch custom metrics | 2 × $0.30/metric-month × 14/30 | 0.2800 |
| CloudWatch standard alarms | 4 × $0.10/alarm-month × 14/30 | 0.1867 |
| S3 request allowance | 10,000 PUT/LIST × $0.005/1,000 + 100,000 GET × $0.0004/1,000 | 0.0900 |
| SNS notifications | Conservative $0.05 reserve; not a measured charge | 0.0500 |
| **AWS scenario total** | Sum before rounding | **20.2753 ≈ $20.28** |

Displayed decimals explain arithmetic, not forecast certainty. CloudWatch account free allowances are deliberately not deducted; Glue's published catalog allowance is explicitly assumed. Rates are regional list-price inputs and must be confirmed in the account. Any enhanced scanning, snapshots, paid CloudWatch dashboards/Insights queries, premium Parameter Store/KMS usage, internet egress beyond applicable allowance, paid Docker/GitHub quota, or domain charges are outside this scenario and require separate rows. Do not use 105 GB as an egress estimate: keep raw files private and serve small results; track account-wide egress eligibility.

**Larger-host sensitivity:** t3.large at $0.0832/h adds $13.9776 over 336 hours, giving **$34.25 AWS** with the same remaining quantities. This is an alternative scenario, not a second host. If retained all month, 730 hours cost $30.368 for medium compute plus $3.65 IPv4, before monthly storage/usage. Stopping EC2 does not stop retained EBS/S3 or idle Elastic IP charges.

**Per-run accounting:** do not bill the same EC2 hours twice when ingestion runs on the already-running host. Record additional compute hours, actual Athena bytes, requests and new retained outputs. One hypothetical 2.2 GB scan at $5/TB costs roughly $0.011 before service rounding/minimums; an entire pipeline may execute many scans. Partition pruning, column selection and continuity joins change billed bytes. Athena has query minimums/rounding: use service-reported billed usage for actuals.

### 10.4 Provisional model comparison, usage estimates and limits

**Pricing verified December 4, 2026; final model selection remains provisional.** Compare standard paid, direct-provider text inference in USD per million tokens. No free credits, batch/flex discounts, prompt-cache discounts or regional premiums are assumed. These are API charges, not consumer ChatGPT/Claude/Gemini subscriptions. Bedrock, Vertex AI or intermediary gateway pricing must be checked separately if selected.

Published rate sources: [Anthropic model pricing](https://platform.claude.com/docs/en/about-claude/pricing), [OpenAI API pricing](https://developers.openai.com/api/docs/pricing), and [Google Gemini Developer API pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite). Anthropic lists Haiku 5.5 at $0.10/$0.50 for prompts up to 100,000 tokens, Sonnet 5.5 at $2/$10, and Opus 5.5 at $4/$20. OpenAI lists GPT-6.2 Sol Standard at $2/$10. Google lists Gemini 3.5 Flash-Lite Standard at $0.30/$2.50, with thinking included in billed output. These selections compare established provider families at several price levels; this is not a popularity ranking or a quality benchmark.

**Common 14-day assumptions (not measured demand):**

- **Expected usage:** 4 users × 5 investigations/day × 14 days = **280 investigations**, averaging **20,000 cumulative input + 3,000 cumulative billed output tokens** each. That is 5.60M input / 0.84M output tokens. Evaluation and tuning runs must occupy part of this allowance, not be added invisibly. The token assumption is a rounded planning case near the previously reported notebook run, not a measured cross-model average.
- **Maximum permitted usage, once implemented:** 4 users × 20/day × 14 days = **1,120 investigations**, each capped at **30,000 cumulative input + 4,000 cumulative billed output tokens** across every call/retry. That is 33.60M input / 4.48M output tokens. This is the modeled token ceiling, not a guarantee on the provider invoice. Follow-up questions consume new investigation slots; paid evaluation runs count against the same project limits.
- **Contingency reserve:** the greater of **$5 or 25% of modeled maximum inference cost**, rounded up to cents. Reserved funds cover uncertainty; they are not expected consumption or extra token permission. Increasing limits, enabling paid tools or changing rates requires explicit rebudgeting. The provision is maximum inference plus contingency, not expected plus maximum.

`cost = (cumulative_input_tokens × input_USD_per_M + cumulative_billed_output_tokens × output_USD_per_M) / 1,000,000`

| Provisional candidate | Direct provider | Input / output per 1M | Expected per investigation | Expected 14 days | Capped per investigation | Maximum 14 days | Contingency | Maximum + contingency provision |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Haiku 5.5 (≤100k prompt) | Anthropic | $0.10 / $0.50 | $0.0035 | $0.98 | $0.0050 | $5.60 | $5.00 | $10.60 |
| Claude Sonnet 5.5 | Anthropic | $2.00 / $10.00 | $0.0700 | $19.60 | $0.1000 | $112.00 | $28.00 | $140.00 |
| Claude Opus 5.5 | Anthropic | $4.00 / $20.00 | $0.1400 | $39.20 | $0.2000 | $224.00 | $56.00 | $280.00 |
| GPT-6.2 Sol | OpenAI | $2.00 / $10.00 | $0.0700 | $19.60 | $0.1000 | $112.00 | $28.00 | $140.00 |
| Gemini 3.5 Flash-Lite | Google | $0.30 / $2.50 | $0.0135 | $3.78 | $0.0190 | $21.28 | $5.32 | $26.60 |

The rows are **alternative single-model scenarios**, not costs to add together. For a multi-model evaluation, charge each actual request to its model and deduct it from the shared investigation and monetary budgets. Identical token envelopes normalize the comparison; actual tokenization, reasoning volume, call count and latency differ by model. Hidden/reasoning output must count toward the 4,000-token cumulative cap where billed; set provider-specific output/reasoning controls and verify usage accounting before claiming enforcement.

**Provisional choice:** keep Haiku 5.5 as the low-cost budgeting reference, not a locked implementation choice. Compare candidates on the same frozen 20-case evidence-grounding/abstention set; check tool calling, schema compliance, unsupported claims, latency, current availability and adapter support. Choose the least costly model that meets the required quality thresholds. No automatic escalation to a more expensive model is budgeted. Store the exact request/returned model IDs and dated service tier in the run log before deployment.

**Previously reported notebook run:** 6 model calls, 4 tool calls, 18,423 input and 3,168 output tokens would cost **$0.0034263** at the verified Haiku short-context rates. This confirms the arithmetic and reference rate, not the actual provider identity or invoice for that run. Prompt history repeated across turns is already part of cumulative input; do not multiply the cumulative total by six again.

The final shared-demo limits below are **planned, not implemented by the current notebook**:

- Allowlisted reference model/rate version; unknown or changed rates fail closed until budgeted. Local provider experiments are reported separately. No arbitrary endpoint/model selection on the public UI.
- At most 6 total model calls and 6 tool calls, including retries/format repair in the corresponding budget; at most one retry for a transient failure, within the same limits.
- At most 30,000 cumulative billed input tokens and 4,000 cumulative billed output tokens per investigation, including tool-turn history and billed reasoning where applicable. Max input question 2,000 characters; bounded structured context and at most two recent exchanges, further truncated to the token budget.
- 30-second maximum model-call timeout, 15-second tool timeout and 60-second wall-clock deadline for the entire investigation; the first exhausted limit wins.
- One active investigation per authenticated user, two globally; 20 investigations/user/day and 80/day project-wide. Follow-up questions consume another investigation allowance. Evaluation runs count too. Browser sessions alone are not trusted identities.
- Reserve estimated input plus worst-case output cost **before each call**. Set per-call maximum output to the remaining allowance. Reconcile provider usage afterward; retain reservations conservatively after ambiguous timeouts to avoid free retries. Include concurrent pending calls in the total. Token counters/unknown pricing need a safety margin, not a false exact-dollar guarantee.
- Use a transactional SQLite quota ledger on persistent EBS for this single-host deployment; it must survive API restarts. Stop new calls on uncertain budget state. Export usage reports to S3. If multiple hosts are added, redesign quota coordination.
- Cache only validated answers, keyed by case, normalized question, evidence/source version, rule/prompt/model version and access scope. Invalidated/stale evidence forces a new investigation; never cache rejected answers. No unbounded chat history.
- When quota/deadline/validation fails, return a safe unavailable/insufficient-evidence state; the deterministic dashboard remains usable. Screen out unsupported intents in code where possible; do not spend another model call merely to reject obvious unrelated chat.

**Budget interpretation and combined course estimate:** with provisional Haiku, expected AI inference is **$0.98**, modeled maximum **$5.60**, contingency **$5.00**, and total AI provision **$10.60**. The existing AWS scenario remains **$20.2753** (AWS prices were not refreshed in this AI-only review). Thus:

| Shared 14-day scenario | Calculation | USD |
| --- | --- | ---: |
| Expected AWS + AI | 20.2753 + 0.98 | **21.26** |
| AWS + maximum token usage | 20.2753 + 5.60 | **25.88** |
| AWS + AI maximum + AI contingency | 20.2753 + 5.60 + 5.00 | **30.88** |
| Rounded overall project reserve | Provision including remaining AWS uncertainty | **50.00** |

The $50 reserve includes the $30.8753 provision; it is not an extra charge. The remaining $19.1247 is unallocated headroom for AWS/measurement uncertainty. It does not cover every alternative above: for example Sonnet or GPT-6.2 Sol would require $160.2753 including the same AWS estimate and their $140 AI provision, before any additional AWS contingency. A model switch must update the project budget, not retain the Haiku total. A larger EC2 host adds the existing $13.9776 sensitivity to each AWS-inclusive figure.

**Exclusions and enforcement:** the estimate excludes taxes, paid web/search tools, hosted retrieval, cache-write/storage charges, audio/images, regional premiums and gateway markups. These features are disabled in the reference scenario; budget them explicitly if adopted. Local evidence tools still consume AWS resources counted separately. Paid thinking/reasoning is included in billed output, not excluded. Reserve funds do not raise the daily/call/token limits. Add an atomic project spending check before calls, stop/abstain when the applicable budget is exhausted, and retain reservations after ambiguous timeouts. Provider spending controls may supplement this, but alerts alone are not a hard cap. Limits and the ledger are still planned; the static demo incurs **$0 inference cost**. Recheck model availability, tier and rates at implementation and before any price/model change.

### 10.5 Enterprise expansion (not part of the course deployment)

[Deployment decision and full tool reassessment](docs/deployment_decision.md) lists the trigger for each omitted tool.

**Enterprise expansion is separate, not deployed or included in that bill:** API replicas/load balancer, durable queued agent jobs, shared transactional database and budgets, independently scalable workers, private networking and managed/HA orchestration as requirements demand. ElastiCache, Kubernetes, Spark and other services are added at measured thresholds, not automatically. Enterprise pricing remains a separate workload-dependent estimate, not the course total.

### 10.6 Measurement and acceptance

Before freezing capacity, run a representative trust-month and the supported dataset with final pipeline code. Capture source/processed bytes, peak RSS, CPU/credit behavior, wall time, all Athena billed scans, query result storage, log volume and request counts. Use exact deployment start/stop timestamps and retained resource inventory. No promise of a narrow error band is justified before these measurements.

Each model call logs request/run ID, dated provider/model, live vs mocked status, prompt/output/cache/reasoning usage as supplied by provider, latency, retries, reservation/actual estimated cost and outcome; never keys or unnecessary loan data. Export one cost table separating shared fixed infrastructure, per-run processing, and per-investigation inference. Reconcile against provider billing and AWS actual usage after billing delay; keep estimates and measured charges distinct. Measure p50/p95 cost/latency across the frozen evaluation set and adversarial long/follow-up questions. Mocked responses cost zero inference and must remain labeled.

Price references: [EC2](https://docs.aws.amazon.com/prescriptive-guidance/latest/optimize-costs-microsoft-workloads/right-size-selection.html), [EBS](https://aws.amazon.com/ebs/pricing/), [S3](https://aws.amazon.com/s3/pricing/), [IPv4](https://aws.amazon.com/vpc/pricing/), [Athena](https://aws.amazon.com/athena/pricing/), [Glue](https://aws.amazon.com/glue/pricing/), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/), [Budgets](https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/), [Claude](https://platform.claude.com/docs/en/about-claude/pricing), [Docker Hub limits](https://docs.docker.com/docker-hub/usage/).

## 11. Conclusion

Read the Loans checks lenders' monthly reports against the loans behind them, publishes only what matches, and helps analysts investigate what does not. Every number can be traced to its source filing. Our prototype already shows both sides: most months match, while a lender like CarMax has recurring differences that deserve an explanation. The same pipeline can grow from 12 trusts to the 501 in the market.

## 12. References

- [SEC EDGAR developer resources and fair access](https://www.sec.gov/about/developer-resources)
- [SEC information for Form ABS-EE filings](https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations/information-form-abs-ee-filings)
- [Form ABS-EE](https://www.sec.gov/files/formabs-ee.pdf)
- [Regulation AB II final rule, 2014](https://www.sec.gov/rules/final/2014/33-9638.pdf)
- Proof-of-concept filings:
  - [Santander Drive 2019-1, Nov 2019 report](https://www.sec.gov/Archives/edgar/data/1765910/000095013119004165/d822227dex991.htm)
  - [CarMax 2019-1, Jul 2022 report](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm)
  - [Ally 2019-1, Feb 2019 report](https://www.sec.gov/Archives/edgar/data/1763799/000176379919000019/aart2019-1_exx99xfebruaryx.htm)
  - [CarMax 2019-1 Exhibit 103 (field definitions)](https://www.sec.gov/Archives/edgar/data/1762278/000125938019000004/exhibit103january2019.xml)
- [EDGAR submissions API (data.sec.gov)](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- [Amazon Athena documentation](https://docs.aws.amazon.com/athena/)
- [AWS Glue Data Catalog](https://docs.aws.amazon.com/glue/)
- [Amazon S3](https://docs.aws.amazon.com/s3/), [Docker Hub](https://docs.docker.com/docker-hub/), [Amazon CloudWatch](https://docs.aws.amazon.com/cloudwatch/)
- [Amazon EC2 documentation](https://docs.aws.amazon.com/ec2/)
- [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
- [systemd timers](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)
- [Apache Parquet](https://parquet.apache.org/docs/), [Apache Arrow (pyarrow)](https://arrow.apache.org/docs/python/), [pandas](https://pandas.pydata.org/docs/), [DuckDB](https://duckdb.org/docs/) (used in the notebook)
- [LiteLLM](https://docs.litellm.ai/)
- [Anthropic Claude API](https://docs.anthropic.com/) (prototype model: Claude Haiku 5.5)
- [Pydantic](https://docs.pydantic.dev/)
- [Chroma](https://docs.trychroma.com/)
- [Sentence Transformers](https://www.sbert.net/) (open-source embedding models)
- [FastAPI](https://fastapi.tiangolo.com/), [React](https://react.dev/)
- [Docker](https://docs.docker.com/), [pytest](https://docs.pytest.org/)
- Existing tools (section 4.3): [Intex cashflow analytics](https://intexcalc.intex.com/main/solutions_cashflow.php), [dv01 loan-level data management](https://www.dv01.co/offerings/data-management), [dv01 auto benchmarks](https://dv01.co/offerings/dv01-prime-and-subprime-auto-benchmarks), [Finsight US ABS loan-level data (CreditFlow Research)](https://creditflowresearch.com/us-abs-loan-level-data-on-edgar), [Moody's Analytics structured finance portal adds ABS (GlobalCapital)](https://www.globalcapital.com/article/n6tzbwfbpyf0/moodys-analytics-adds-abs-to-expanding-structured-finance-portal)

### December 4 proposal preview and review

The [offline proposal preview](mockup/proposal-demo.html) embeds the 13 saved notebook records: Santander, CarMax and an Ally whole-month hold. Download and open the HTML locally; GitHub file view does not run it. Rebuild with `python scripts/build_proposal_demo.py`. It is a static proposal artifact, not the final React/API deployment. Held required inputs suppress derived rates; explanations are scripted and review notes are session-only.

The [follow-up notebook review](docs/notebook_review_2026_12_04.md) confirms targeted parsing fixes, but missing-input gates, grounding and execution limits remain unresolved. The saved run predates the fixes; no fresh SEC/model rerun is claimed. See [Sai’s walkthrough](docs/sai_proposal_walkthrough.md) and the [submission checklist](docs/submission_checklist.md). The Codelab and video are linked at the top of this README. Grader access and final video duration still need verification.

### Run the notebook-data demo on localhost

From the repository root, run:

```sh
python3 scripts/serve_proposal_demo.py
```

Open <http://localhost:8000>. Python 3 is the only dependency; no npm install, Docker, AWS credentials or model key is required. Use `--port 8001` if port 8000 is occupied. Stop with Ctrl+C. The launcher rebuilds the page from `notebooks/outputs/check_records.json` each time it starts; restart after Guna updates that export.

The demo provides case selection, check comparisons, SEC evidence links, an eligible delinquency rate, scripted explanations and exportable session notes. It has no live pipeline, model calls or persistent review backend. Notebook limitations remain visible. For direct offline opening, use `mockup/proposal-demo.html`.

**Analyst workspace demo:** sign in with username `Analyst` and password `analyst` (case-sensitive). This client-side login is for demonstration only, not secure authentication. The redesigned sidebar provides Dashboard, Verification, Assistant and Reviews. The dashboard uses the original 13 saved records; the assistant is scripted, and review notes remain session-only. If the local server is already running, stop it with Ctrl+C and restart it to load the redesign.

**Codelab contribution ready:** [Sai’s application and deployment module](docs/sai_codelab.md) provides localhost setup, the three-case walkthrough, diagrams, ownership and cost-assumption boundaries. This is the local application/deployment contribution; the team Codelab is linked at the top of this README. Its final contents and grader access still need verification. Published candidate rates and provisional usage budgets are verified in §10.4; confirm the chosen provider, exact model and enforced limits before deployment.
