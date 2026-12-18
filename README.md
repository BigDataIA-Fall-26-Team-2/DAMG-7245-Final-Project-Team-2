# Final project proposal

[Revised proposal video](https://northeastern-my.sharepoint.com/:v:/g/personal/nandavarapu_s_northeastern_edu/IQAhTZUE2UQISp728cDzeKvDAaTJLojqxqwsz2kklNn641M?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJPbmVEcml2ZUZvckJ1c2luZXNzIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXciLCJyZWZlcnJhbFZpZXciOiJNeUZpbGVzTGlua0NvcHkifX0&e=Ringoa)

[Final demo video](https://northeastern-my.sharepoint.com/:v:/g/personal/nandavarapu_s_northeastern_edu/IQD4VB_eeZY7SaMj_JGvxRGUARJzSWIlQOvqHslWuln16v0?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJPbmVEcml2ZUZvckJ1c2luZXNzIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXciLCJyZWZlcnJhbFZpZXciOiJNeUZpbGVzTGlua0NvcHkifX0&e=VEcxAO)

Final Codelab: https://bigdataia-fall-26-team-2.github.io/DAMG-7245-Final-Project-Team-2/read-the-loans-final/

## Team and attestation

**DAMG 7245 · Big Data and Intelligent Analytics · Fall 2026 · Team 2**

| Member | Contribution |
| --- | --- |
| Sai Lokesh Reddy Nandavarapu | 27% |
| Sai Gunavardhan | 27% |
| Dhruvi Mehta | 23% |
| Shravya Ushake | 23% |

**WE ATTEST THAT WE HAVEN'T USED ANY OTHER STUDENTS' WORK IN OUR ASSIGNMENT AND ABIDE BY THE POLICIES LISTED IN THE STUDENT HANDBOOK.**

## 1. Title

**Read the Loans: Auto-Loan Credit Analysis and Memo Review**

## 2. Introduction

### 2.1 Background

To prepare a monthly credit memo, an analyst may compare reports from several auto-loan trusts and look back at earlier months. Once a finding becomes a sentence in the memo, the reviewer has to trace it back to the right trust, month and report line. Even with both reports open, the reviewer still needs to know which measure the writer meant.

For example, CarMax Auto Owner Trust 2019-1 had four more loans over 30 days late at the end of July 2022 than at the end of June, yet their total balance fell by $415,179.38. More loans were late, but together they owed less. [June filing, line 74](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000038/a2019-1ex991071522.htm) · [July filing, line 74](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm)

### 2.2 Objective

Our goal is to help credit analysts investigate changes across auto-loan trusts and help reviewers verify the resulting memo claims without retracing every loan-performance number (such as a late-loan count, late balance or late share) by hand.

- **Data engineering.** Deliver a batch pipeline that checks SEC EDGAR for new filings and downloads loan records and servicer reports for the supported trusts. It checks reporting periods, missing fields and duplicate loan IDs, then saves the cleaned data as Parquet in S3. The pipeline calculates late-loan counts, balances and rates, compares them with the servicer’s reported numbers where comparable, and publishes a shared dataset with each measure’s definition, calculation, filing reference and verification status.
- **Agentic analysis.** The agent uses guarded, read-only SQL to answer plain-English questions and checks memo wording against the same measures. It retrieves the lender’s filing definition when wording matters and flags claims that are unclear or compare measures with different definitions.
- **Cloud deployment.** Run the web app and Python pipeline with Docker Compose on one AWS EC2 instance. On EC2, systemd polls EDGAR every 15 minutes. The separate daily timer is off. Amazon S3 stores original filings, Parquet datasets and evidence. Glue Data Catalog defines the tables, and Athena queries the data in S3. GitHub Actions tests the code, publishes versioned images to Docker Hub and deploys them to EC2 using an AWS IAM role. CloudWatch raises pipeline failure alarms and sends notifications through SNS. Web and API log shipping awaits EC2 activation.
- **User-facing application.** Deliver a React web app backed by a FastAPI API. The Dashboard lets analysts compare monthly trends across supported trusts and open the calculation and filing behind each loan-performance number. Ask the Data answers plain-English questions using guarded SQL over the same measures. Memo Review lets analysts write or draft a memo from selected loan-performance numbers, and reviewers can click claims to inspect their evidence, request edits, or approve the memo. Analysts can export the approved version to Word with filing references.

## 3. Project overview

### 3.1 Scope

1. **Collect.** The EDGAR watcher checks for new and corrected filings every 15 minutes. The pipeline downloads loan-level XML, servicer reports and available field definitions when filings change. It will also load historical months on demand. Keep the original files in S3 and record the trust, reporting period and filing version, including amendments.
2. **Transform and validate.** Process trust-months in parallel and write typed loan records and servicer-report numbers to Parquet in S3. Check required fields, duplicate IDs and reporting periods. Verify the conversion by comparing record counts and selected loan IDs, dates and balances directly against the source XML.
3. **Publish measures and evidence.** Register the datasets in Glue and use Athena to calculate the count, balance and pool share of loans more than 30 days late. Compare each result with the corresponding report line where available. Save its definition, inputs, source and check status for all three screens. Each run will list which trust-months passed, failed or lacked comparable evidence; failed months can be retried individually.

4. **Use the results.** The AWS-hosted app will share the same measures and filing evidence across three screens:

   - **Dashboard.** Select a trust and month, follow trends, and compare trusts with compatible definitions. Click a loan-performance number to see its calculation, reported value, verification status and filing.
   - **Ask the Data.** Ask a question in plain English. The agent asks for clarification when needed or generates SQL. The backend validates the query, limits runtime and data scanned, and returns the query-result numbers and their sources from approved read-only views. Questions are kept as chats that only their owner can see, and a follow-up such as “And in November?” keeps the trust and measure of the chat's earlier questions.
   - **Memo Review.** Write a memo or draft from selected loan-performance numbers. The app flags ambiguous or unsupported claims. Reviewers can inspect the evidence, ask a follow-up, and approve or return the memo for edits. Analysts can export the approved memo to Word with references.

5. **Evaluate the workflow.** Log query outcomes and model usage, compare answers with independently checked results, and measure review time and accuracy against manual review.

CarMax in June and July 2022 is our worked example. Bond pricing, trading recommendations and loss forecasts are outside the project.

### 3.2 Stakeholders and end users

| Stakeholder | What makes their work harder | How Read the Loans helps |
| --- | --- | --- |
| Credit analysts | Comparing trusts and months involves finding figures across filings and checking that the measures mean the same thing. | They can compare trends or ask plain-English questions, then use figures with filing references in a draft memo. |
| Memo reviewers | A draft may leave the measure unclear or omit the inputs behind a calculation. Reviewing it can mean reopening filings and redoing the math. | They can click a figure to see its definition, calculation and sources before approving the claim or requesting an edit. |
| Portfolio managers and credit teams | A figure in a monthly update can be hard to verify when its source is missing. | They receive the approved Word memo with filing references they can follow during the portfolio review. |

## 4. Problem statement

### 4.1 Current challenges

| Challenge | Example and impact |
| --- | --- |
| Finding the right files | The loan records, monthly totals and field explanations are in separate filings. For example, CarMax’s June 2022 activity appears in a report filed in July. Matching on filing month alone can pair the wrong records. The 12-trust sample also includes six amended servicer reports and one amended loan file, so the filing version matters. [June CarMax certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000038/a2019-1ex991071522.htm) |
| Checking large files | The earlier sample contained 97.2 GB of loan XML. A missing loan row or a blank balance treated as zero can distort a calculated total. Even when a total matches the servicer report, reviewers still need checks on individual loan IDs, dates and amounts to verify the conversion. |
| Comparing definitions | Similar labels can hide different calculations. For example, CarMax’s line 74f expresses delinquency as a share of the pool’s dollar balance. A percentage of loan accounts answers a different question. Any comparison needs the original definition and denominator. [July CarMax certificate, lines 5 and 74](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm) |
| Interpreting memo wording and questions | “Delinquency rose in July” could mean more loans were late, more dollars were late, or a larger share of the pool was late. In the CarMax example, the count rose by four, late dollars fell by $415,179.38, and the share rose from 5.7598% to 5.9794%. A reviewer or AI assistant can reach the wrong conclusion by choosing the wrong measure. [June certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000038/a2019-1ex991071522.htm) · [July certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm) |
| Tracing calculations and recognizing missing evidence | The $415,179.38 change comes from subtracting two monthly balances, so a reviewer needs both filing lines to reproduce it. The increase of four late loans is a net change. To establish how many loans newly became late, the analyst would need to follow individual loans across periods. |

### 4.2 Opportunities

A credit analyst preparing a monthly memo notices that CarMax’s late-balance share rose and wants to know whether late dollars rose too. With the filings alone, the analyst opens the June and July reports, finds the late balance in each, and subtracts the two amounts. The app shows both balances side by side, calculates the $415,179.38 decrease, and lets the analyst add the finding to the memo with both filing references attached.

When the reviewer reads that late balances fell by $415,179.38, they would normally reopen both reports, find the same lines, and redo the subtraction. In the app, they click the figure to see both inputs, the calculation, and the filing links beside the sentence. They can approve the claim or request a correction. The portfolio team receives the approved memo with those references.

The opportunity is to avoid looking up and calculating the same figures twice. The analyst can carry the evidence into the draft, and the reviewer can use it to check the claim. We will compare assisted and manual review using the filings. Our target is fewer missed errors without more review time.

## 5. Methodology

### 5.1 Data sources

All data is public and comes from [SEC EDGAR](https://www.sec.gov/edgar). Under Regulation AB II, every public auto-loan trust files a monthly servicer report and a loan-level data file. We do not buy data, scrape private websites or use personal data beyond what the SEC publishes. The only other input is the memo text that the analyst writes in our application.

| Source | Access and format | What it contains | How we use it |
| --- | --- | --- | --- |
| EDGAR submissions API (`data.sec.gov`) | REST API, JSON | Every filing of a trust: form type, accession number, filing date and reporting period | Find each month’s filings, tell the collection month apart from the filing date, and detect gaps |
| EDGAR filing indexes (`sec.gov/Archives`) | JSON and HTML | The documents inside each filing | Locate the servicer report and the loan file in each filing |
| Form 10-D, Exhibit 99.1: monthly servicer certificate | HTML, laid out differently by each lender | The lender’s published totals with line numbers, for example CarMax lines 5, 6 and 74a–f | Extract published amounts, counts, line references and printed formulas |
| Form ABS-EE, Exhibit 102: loan-level file | XML, one record per loan per month, about 60 fields | Balances, days late, payments, charge-offs, credit score, payment-to-income, vehicle details | Recompute counts and balances independently from individual loans |
| Form ABS-EE, Exhibit 103: field explanations | XML with free text, about 11–33 KB per trust | The lender’s own notes on how it fills each field and any exceptions | Field meanings and lender-specific exceptions. Definitions of report lines, such as “past due”, come from the servicer certificate, not Exhibit 103 |
| Corrected filings (10-D/A and ABS-EE/A) | Same formats as above | A corrected version of a month’s report or loan file | Detect and use the correct version of a month |
| Analyst memo drafts | Text entered in the application | The sentences and loan-performance numbers that the reviewer must approve | The claims we check against the filings |

We access EDGAR within the [SEC’s fair-access rules](https://www.sec.gov/about/developer-resources), which allow at most 10 requests per second: our downloader declares a User-Agent, stays at 8 requests per second and records every file’s URL, size, SHA-256 fingerprint and download time in a manifest.

**Data volume.** The volume numbers below come from our download manifest and the converted files.

| Scope | Volume |
| --- | --- |
| Already processed in our feasibility work: 12 trusts from 4 lenders (Santander, AmeriCredit, Ally, CarMax) | 599 monthly loan files totalling 97.2 GB of XML (about 162 MB per file); 29,658,785 loan-month records; 1,575 report and index files (0.47 GB); 2.19 GB after conversion to Parquet |
| Core demonstration for memo review | CarMax Auto Owner Trust 2019-1, June and July 2022 collection periods: two servicer certificates and two loan files of about 160 MB each |
| Final AWS pipeline | We will confirm how many trusts and months the deployed pipeline processes and how many have validated end-to-end claim support |

**Why this is big data.**

- **Volume:** 12 trusts already produce 97.2 GB of XML and 29.7 million loan-month records. One loan file is about 160 MB, too large for a spreadsheet and slow to parse in memory, and every additional trust adds a file each month.
- **Velocity:** each active trust files a new report and loan file every month, and corrected versions can arrive later, so the data keeps growing and must be rechecked. Our 12 trusts already include 6 corrected reports (10-D/A) and 1 corrected loan file (ABS-EE/A).
- **Variety:** one claim check needs XML loan records, lender-specific HTML reports, free-text field explanations, a JSON filing index and the analyst’s own sentence.
- **Veracity:** the same label can mean different things at different lenders, a report can be paired with the wrong month’s loan file, and a month can exist in two versions. Every loan-performance number must be traced to its source before a reviewer relies on it.

Converting the XML to columnar Parquet makes the data about 44 times smaller (97.2 GB to 2.19 GB), so it can be queried with SQL instead of parsing XML files one at a time.

### 5.2 Technology stack

| Layer | Choice | Why |
| --- | --- | --- |
| Cloud | AWS | One account covers storage, SQL, compute, access control and logs |
| Storage | Amazon S3, Parquet | Durable, low-cost storage for the original filings, manifests and processed data. Parquet is columnar and about 44 times smaller than the XML (97.2 GB to 2.19 GB) |
| Ingestion and parsing | Python with a streaming XML parser and PyArrow | Reads 160 MB loan files without loading them whole into memory and writes typed Parquet partitioned by trust |
| Compute | Python batch job in Docker on one EC2 host, with a process pool | Each trust-month is independent, so it is processed in parallel across cores. After conversion the data is a few GB, so Spark or EMR would add cost and operations without benefit |
| Orchestration | 15-minute EDGAR watcher on EC2, plus a manual command for backfills and reruns | Clean polls with no filing changes skip the download and rebuild. The separate daily timer is off. Analyst Refresh is merged and requires a production rollout and EC2 path trigger. |
| Analytics and SQL | Amazon Athena with the AWS Glue Data Catalog; DuckDB locally | Athena runs SQL directly on Parquet in S3 and is paid per query. Glue holds the table definitions. DuckDB runs the same SQL on a laptop and in tests |
| LLM provider | One model, chosen by evaluation and called through its provider’s official Python SDK; Claude Haiku 5.5 as the budgeting reference | One fixed model is simpler to secure, budget and log. The model is chosen on evaluation results, not price alone |
| Model evaluation | LiteLLM, for testing only | Runs the same test set against several candidate models through one interface, so we can compare accuracy, latency and cost before choosing. The deployed application does not use LiteLLM |
| Agent orchestration | Plain Python tool-calling loop with four typed, read-only tools: three evidence tools for claim checking and one guarded text-to-SQL tool for analyst data questions | A fixed flow with few tools is easier to limit, test and explain than a framework |
| Text-to-SQL guard | sqlglot SQL parser, read-only database role, Athena workgroup with a scan limit | Generated SQL runs only if it is a single SELECT on approved views and columns, with a row limit; the database role cannot change data |
| Validation | Pydantic | Enforces the structure of model outputs and API requests and responses |
| Vector store | Chroma, only if evaluation justifies it | The final delivery starts with direct lookup of reviewed definitions. Semantic search is added only if it beats direct lookup on our test set |
| API | FastAPI | Typed REST endpoints with Pydantic and automatic OpenAPI documentation |
| Front end | React | The memo workspace needs the sentence and its evidence side by side, flags on each claim and an approval flow, which a simple dashboard tool cannot provide well |
| Document export | python-docx | Produces the reviewed Word memo with its filing references |
| Deployment | Docker Compose on EC2, Docker Hub, IAM | The same containers run locally and in the cloud. IAM limits what each service can access |
| CI/CD | GitHub Actions | Runs tests on every push and deploys after the tests pass |
| Monitoring | Amazon CloudWatch, SNS and a token and cost log | Central logs and alarms for app and pipeline failures, email notifications through SNS, and a record of model calls, tokens, cost and latency |

**Not used, and why.** Airflow, DVC and Jenkins are not needed for one scheduled batch job on one host. Spark, EMR and Kubernetes are not needed at this data size. LangGraph is not needed for a short, fixed tool flow. The evidence tools in the final delivery are Python functions; an MCP server is not part of the final delivery.

### 5.3 Architecture

The system has two paths. The **batch path** downloads filings, converts and checks them, and publishes measures with their evidence. The **request path** serves the three screens of the web app: **Dashboard**, **Ask the Data** and **Memo Review**. All three read the same measures and evidence, so a loan-performance number means the same thing on every screen. Routine clicks read prepared records and need no model call.

Each part of the architecture has its own diagram below.

#### Diagram 1: System architecture

```mermaid
flowchart TB
    SEC["SEC EDGAR<br/>10-D and ABS-EE filings, submissions API"]
    subgraph BATCH["Batch path: pipeline container, Docker Compose on EC2"]
        TIMER["systemd timer or manual backfill command"] --> PIPE["Python pipeline<br/>urllib download, ElementTree parse, PyArrow write"]
    end
    subgraph AWSDATA["AWS data layer"]
        S3[("Amazon S3<br/>original filings, Parquet, evidence")]
        GLUE["AWS Glue Data Catalog<br/>table definitions"] --> ATH["Amazon Athena<br/>SQL on Parquet"]
    end
    subgraph APP["Request path: web and api containers, Docker Compose on EC2"]
        UI["web container: Nginx + React<br/>Dashboard, Ask the Data, Memo Review"] <--> API["api container: FastAPI + Pydantic"]
        API --> GUARD["Guardrails<br/>Pydantic schemas, sqlglot SQL guard, limits"]
        GUARD --> AGENT["Agent: Python tool-calling loop<br/>four read-only tools"]
        API --> STORE[("Memo versions and decisions<br/>SQLite or PostgreSQL, to be decided")]
        API --> DOCX["Word export<br/>python-docx"]
    end
    LLM["Chosen LLM<br/>provider SDK, selected by LiteLLM tests"]
    OPS["Amazon CloudWatch logs and alarms<br/>Amazon SNS email, token and cost log"]
    SEC --> PIPE --> S3
    S3 --> GLUE
    API --> ATH
    AGENT --> ATH
    AGENT <--> LLM
    BATCH -.-> OPS
    APP -.-> OPS
```

#### Diagram 2: Data pipeline (batch path)

```mermaid
flowchart TD
    T["systemd timer or manual backfill command"] --> D["List filings per trust<br/>EDGAR submissions API, Python urllib"]
    D --> N{"New or corrected filing?"}
    N -->|no| Z["Nothing to do"]
    N -->|yes| DL["Download report and loan file<br/>Python urllib, 8 requests per second, SHA-256 manifest"]
    DL --> RAW[("Amazon S3<br/>original files and manifest")]
    RAW --> PAIR["Pair report and loan file by collection period<br/>use the corrected version when one exists"]
    PAIR --> PAR["Parse in parallel, one trust-month per worker<br/>Python process pool, ElementTree iterparse"]
    PAR --> AUD{"Audit<br/>month matches, no duplicate loan IDs, required fields present"}
    AUD -->|fail| HOLD["Hold the trust-month with a reason<br/>retry individually"]
    AUD -->|pass| PQ[("Amazon S3 Parquet, written with PyArrow<br/>partitioned by trust")]
    PQ --> FID["Conversion check against source XML<br/>record counts, sample loan IDs, dates, balances"]
    FID --> MEAS["Measures: late count, late balance, pool share<br/>Amazon Athena SQL, DuckDB locally and in tests"]
    MEAS --> CMP{"Compare with the matching report line<br/>exact to the cent, or within $2 for<br/>whole-dollar lines of at least $1,000"}
    CMP -->|match| OK["Status: reconciled"]
    CMP -->|differs| DIFF["Status: not reconciled, both values kept"]
    CMP -->|no comparable line| NA["Status: no comparable evidence"]
    OK --> EV[("Amazon S3: measures and evidence<br/>definition, inputs, source, status")]
    DIFF --> EV
    NA --> EV
    EV --> RUN["Run report and logs<br/>Amazon CloudWatch, SNS alert on failure"]
```

#### Diagram 3: Deployment and CI/CD

```mermaid
flowchart LR
    DEV["Developer push or pull request<br/>GitHub"] --> GA["GitHub Actions"]
    GA --> TEST["Unit and mocked agent tests<br/>pytest"]
    TEST -->|pass, merged to main| BUILD["Build versioned images<br/>Docker"]
    BUILD --> HUB["Docker Hub<br/>web, api, pipeline images"]
    GA --> ROLE["AWS IAM role<br/>GitHub OIDC, no stored keys"]
    ROLE --> EC2["Amazon EC2 host"]
    HUB --> EC2
    subgraph EC2HOST["Docker Compose on EC2"]
        WEB["web: Nginx + React"]
        APIC["api: FastAPI"]
        RUNNER["pipeline: Python batch<br/>started by systemd timer"]
    end
    EC2 --> EC2HOST
    EC2HOST --> CW["Amazon CloudWatch<br/>logs and alarms"]
    CW --> SNS["Amazon SNS<br/>email on failure"]
    EC2HOST --> S3B[("Amazon S3")]
    EC2HOST --> ATHB["Amazon Athena"]
```

#### Diagram 4: Dashboard data flow

```mermaid
flowchart TD
    A["Analyst selects a trust and months<br/>React Dashboard"] --> B["FastAPI reads published measures<br/>Amazon Athena or prepared records in S3"]
    B --> C["Trend chart<br/>late count, late balance, pool share by month"]
    C --> D{"Compare with another trust?"}
    D -->|same definition| E["Show both trusts side by side"]
    D -->|different definition| F["Comparison blocked with an explanation"]
    C --> G["Analyst clicks a loan-performance number"]
    G --> H["Evidence panel<br/>calculation, reported value, status, SEC filing link"]
    H --> I["Add the loan-performance number to a memo draft"]
```

#### Diagram 5: Ask the Data (text-to-SQL)

```mermaid
flowchart TD
    Q["Analyst asks a question in plain English<br/>React Ask the Data"] --> C1{"Input check in FastAPI<br/>supported topic and length?"}
    C1 -->|no| L["Clear limitation, no model call"]
    C1 -->|yes| CL{"Question clear?"}
    CL -->|no| ASK["Agent asks the analyst to clarify"]
    CL -->|yes| G["Agent writes SQL from approved views and definitions<br/>chosen LLM"]
    G --> P{"SQL guard: sqlglot<br/>single SELECT, approved views and columns, row limit?"}
    P -->|no| R1["One repair attempt, then limitation"]
    P -->|yes| A["Amazon Athena runs the query<br/>read-only role, workgroup scan limit"]
    A --> T["Result, SQL, definitions and sources<br/>validated with Pydantic, shown in React"]
    T --> U["A query-result number used in a memo is checked like any other claim"]
```

#### Diagram 6: Memo Review, one claim and its evidence

```mermaid
flowchart TD
    B["Analyst writes or drafts the memo<br/>React Memo Review"] --> C["Split into sentences, find numerical claims<br/>Python in FastAPI"]
    C -->|no supported claim| N["Label: not checked, manual review"]
    C --> D{"Python rules map the sentence<br/>to one approved measure?"}
    D -->|yes| F["Structured claim, Pydantic<br/>measure, unit, periods, direction, value"]
    D -->|no| E["Agent reads the wording, chosen LLM<br/>retrieves the lender definition if needed"]
    E --> V{"Valid Pydantic schema<br/>and approved measure?"}
    V -->|no| I["Insufficient evidence, or ask the analyst to clarify"]
    V -->|yes| F
    F --> G["Evidence tools fetch loan-performance numbers, formulas, report lines<br/>prepared records in S3, Amazon Athena"]
    G --> H{"Python compares claim with evidence"}
    H --> S["Supported"]
    H --> X["Contradicted"]
    H --> M["Ambiguous: measures disagree, cited wording suggested"]
    H --> I
    S --> R["Reviewer inspects the evidence panel<br/>React"]
    X --> R
    M --> R
    I --> R
```

#### Diagram 7: How a claim gets its verdict

Diagram 6 ends in one comparison step. This diagram shows that step in detail, using the July 2022 sentence from the introduction.

```mermaid
flowchart TD
    A["Structured claim from Diagram 6<br/>example: Delinquency increased in July 2022, CarMax 2019-1"] --> B{"Published evidence for this trust,<br/>these months and this measure?"}
    B -->|no| I["Insufficient evidence"]
    B -->|yes| D{"Does the sentence name one measure?<br/>Python rules on the Pydantic claim"}
    D -->|"yes, count, balance or share"| E{"Value, unit, months and direction all match<br/>the published measure, within its reviewed tolerance?"}
    E -->|yes| S["Supported"]
    E -->|"no, wrong value, unit, month or direction"| X["Contradicted"]
    D -->|"no, delinquency can mean all three"| F["Fetch all three measures for both months<br/>evidence tools, Amazon Athena on Parquet, report line 74"]
    F --> G["Late loan count: 1,331 to 1,335, up 4<br/>Late balance: down $415,179.38<br/>Share of pool balance: 5.7598% to 5.9794%, up"]
    G --> H{"Do all three move the same way?"}
    H -->|"yes, as the memo says"| S
    H -->|"yes, against the memo"| X
    H -->|no| M["Ambiguous<br/>suggested cited wording: four more loans were over 30 days late,<br/>but their balance fell by $415,179.38"]
    S --> R["Reviewer sees the verdict, the loan-performance numbers and the SEC filing links<br/>React evidence panel"]
    X --> R
    M --> R
    I --> R
```

#### Diagram 8: Review and approval (human in the loop)

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Checked: analyst runs the claim check in FastAPI
    Checked --> InReview: analyst submits the memo version
    InReview --> Draft: reviewer returns it for edits
    InReview --> Approved: reviewer approves this version, saved in the memo store
    Approved --> Draft: any edit to a material claim cancels approval
    Approved --> Exported: Word export with python-docx and filing references
    Exported --> [*]
```

**How the architecture covers each part**

| Part | Where it happens |
| --- | --- |
| Data ingestion | Diagram 2. The timer, or a manual command for backfills, lists each trust’s filings through the EDGAR submissions API, downloads new and corrected filings, pairs each servicer report with the loan file for the **same collection period** (not the same filing date) and records each file’s URL, accession number, period and SHA-256 fingerprint |
| Cleaning and preprocessing | Diagram 2. Parsers type every field, keep money as exact decimals, keep missing values as null (never zero) and keep text codes such as a credit score of “NONE” in a separate column. Audits check duplicate loan IDs, missing required fields and that the loan file covers the report’s month. A trust-month that fails is held with a reason and can be retried on its own |
| Parallel big-data transformation | Diagram 2. Each trust-month is independent, so a process pool converts loan files to Parquet in parallel. Athena then calculates the measures as SQL across all Parquet partitions |
| Embedding and vector pipelines | The final delivery uses direct lookup of reviewed definitions. If evaluation shows that semantic search finds the right passage more often, Exhibit 103 passages are embedded once per filing version in the batch job and stored in Chroma with trust and version tags |
| LLM workflows | Diagrams 5, 6 and 7. The agent turns plain-English questions into read-only SQL on approved views, reads memo wording and maps it to an approved measure, retrieves the lender’s definition when wording matters, asks for clarification and answers follow-up questions about a selected claim. Python and SQL do all arithmetic (5.5) |
| Guardrail and moderation layers | Between the API and the model: input checks before any model call; schema, evidence and limit checks after it. Generated SQL runs only if it is a single SELECT on approved views and columns, within row and scan limits. A citation is accepted only if trust, period, measure, unit and direction all match (5.6) |
| HITL decision points | Diagram 8. A reviewer approves or returns every memo version; any edit to a material claim cancels approval. A person approves any definition proposed from filing text before it is used. Sentences the tool cannot check are labelled for manual review, never marked verified |
| REST API endpoints | Listed below |
| Front-end application | Diagrams 4 to 8. React app with three screens: Dashboard (trends, comparisons, evidence), Ask the Data (a chat with saved chats and follow-up questions; each answer shows the SQL, result and sources) and Memo Review (claims marked by verdict, evidence beside each sentence, follow-up questions, approval and Word export). The date the data was last updated is always shown |
| Deployment and operations | Diagram 3. GitHub Actions tests the code, publishes versioned images to Docker Hub and deploys them to EC2 through an AWS IAM role. CloudWatch raises pipeline failure alarms with SNS notifications. The web and API logging configuration is merged in #97 and awaits EC2 activation and verification |

**REST API endpoints (FastAPI, planned)**

| Method and path | Screen | Purpose |
| --- | --- | --- |
| `GET /health` | All | Service status and the date the data was last updated |
| `GET /trusts` | All | Supported trusts and their collection periods |
| `GET /trusts/{trust_id}/measures` | Dashboard | Monthly values of each measure with its verification status |
| `GET /compare` | Dashboard | Compare a measure across trusts that use the same definition |
| `GET /evidence/{evidence_id}` | All | Calculation, inputs, reported value, report line, filing link and verification status |
| `POST /ask` | Ask the Data | Plain-English question, with an optional `chat_id` for a follow-up; returns the validated SQL, the result, definitions and sources, or a clear limitation, and the chat it was saved in |
| `GET /ask/chats`, `GET /ask/chats/{chat_id}`, `DELETE /ask/chats/{chat_id}` | Ask the Data | The signed-in user's own saved chats: list, open with every question and answer, delete |
| `POST /memos` | Memo Review | Create a memo, blank or drafted from selected loan-performance numbers |
| `PUT /memos/{memo_id}` | Memo Review | Save a new memo version; edited claims lose their approval |
| `POST /memos/{memo_id}/versions/{version}/check` | Memo Review | Check every supported claim; returns verdicts with evidence IDs |
| `POST /memos/{memo_id}/claims/{claim_id}/questions` | Memo Review | Follow-up question about a selected claim or definition |
| `POST /memos/{memo_id}/versions/{version}/decision` | Memo Review | Reviewer approves the version or returns it for edits, with notes |
| `GET /memos/{memo_id}/versions/{version}/export` | Memo Review | Word export of an approved version with filing references |

### 5.4 Data processing and transformation

We process the data in batches. The unit of work is a **trust-month**: one trust's servicer report and loan file for one collection period. Each trust-month is downloaded, converted, checked and published on its own, so one bad month never blocks the others.

**Batch processing, not streaming.** Each trust files one servicer report and one loan file a month, and corrections arrive later as separate filings. The data never arrives as a continuous stream, so streaming tools such as Kafka or Spark Streaming would add cost without making any number more current. In production, a timer polls EDGAR filing metadata every 15 minutes. New or corrected filings trigger download, validation and publication. A clean poll with no changes skips those steps. The same pipeline supports manual backfills and reruns. The feasibility run covered 599 monthly loan files. The December 14 evidence audit covered 604 trust-months across 12 trusts, with 504 passed, 73 failed, 24 held and 3 not comparable.

**Processing strategy**

1. **Find new work.** The batch lists each trust's filings through the EDGAR submissions API and compares them with the manifest of files already downloaded. Only new or corrected filings are downloaded, at no more than 8 requests per second.
2. **Pair by collection period.** Each servicer report is paired with the loan file for the same collection period, not with the file filed on the same day. Our prototype paired by filing date, and when a lender filed two loan files on one day it picked the wrong month. Our month check caught and held those 5 months. Pairing by collection period fixes this.
3. **Use corrected filings.** When an amendment changes the selected filing, the pipeline reprocesses the month. The manifest retains earlier filing accessions. A queryable history of the earlier month’s measures by accession is pending (#58).
4. **Convert in parallel.** Trust-months are independent, so several worker processes convert loan files at the same time. Each worker streams the XML with ElementTree iterparse instead of loading the whole document. The prototype used three threads. We will use processes, because XML parsing is limited by the processor, not the network.
5. **Audit before publishing.** A month is held, with its reason, if the loan file does not cover the report's month, loan IDs repeat or required fields are missing. A held month can be retried on its own. A difference from the servicer report does not hold a month. It becomes a status on that measure (Diagram 2). In the prototype, 97 of our 102 held months were held only because a balance differed from the report, so this change keeps those months visible with both values shown.
6. **Coverage gaps and filing delays.** The filing plan tracks gaps between known months. A daily report listing every expected missing month and a per-trust late-filing flag are pending (#58).
7. **Rerun safely.** Running the batch twice gives the same tables. Each month records the rules version, a fingerprint of the code and the run ID. When a rule changes, the affected months are recomputed from the stored files without downloading them again.

**Data formats**

| Data | Format | Why |
| --- | --- | --- |
| Loan files (Exhibit 102) | XML, kept as filed in S3 | The source of record. The conversion is checked against it, and any month can be converted again |
| Servicer reports (Exhibit 99.1) | HTML, kept as filed in S3 | The source of the printed report lines and their wording |
| Field notes (Exhibit 103) | XML, kept as filed in S3 | Field meanings and lender-specific exceptions |
| Converted data | Apache Parquet with zstd compression | Columnar and typed. About 44 times smaller than the XML (97.2 GB to 2.19 GB). Athena and DuckDB read it directly |
| Manifest and run log | JSON Lines | One line per downloaded file or run, easy to append and audit |

The prototype deleted each XML file after converting it, to save disk space. On AWS the original files stay in S3.

**Storage schemas**

The Parquet tables live in S3, are registered in the Glue Data Catalog and are partitioned by trust. Queries filter by collection period within the selected trust partition. Memo versions and review decisions are not stored here. They are kept in the memo store described in 5.3.

| Table | One row per | Main columns | In the prototype |
| --- | --- | --- | --- |
| `filings` | Downloaded file | Trust, accession number, form type (10-D, 10-D/A, ABS-EE, ABS-EE/A), collection period, URL, size, SHA-256 fingerprint, download time | `manifest.jsonl`, 2,174 rows |
| `loan_month` | Loan in one trust-month | Loan ID and the typed fields of Schedule AL, the SEC's standard list of auto-loan fields (balances, days late, interest rate, term, credit score, vehicle, payments), plus trust, period and accession number | Feasibility run: 599 files, 69 columns, 29,658,785 rows |
| `report_lines` | Printed line in one servicer report | Line ID (for example 74e), label as printed, value, unit, accession number, version | Read by the 24 rules in `labels.py` (6 items for each of 4 lenders) |
| `trust_month` | Trust-month | Report and loan file used, corrected or not, held or published, reason, rules version, code fingerprint, run ID | `evidence_months.parquet` |
| `definitions` | Measure for one lender | Unit, days-late threshold, numerator, denominator, period basis, source line, approved by, version | Notes in `labels.py`. The reviewed table is new |
| `measures` | Measure in one trust-month | Measure, value, definition version, status | Partly in `reconciliation_items.parquet`, 5,990 rows |
| `evidence` | Measure value | Formula, input values, report line, filing link, status (reconciled, not reconciled, no comparable evidence) | Partly in `reconciliation_items.parquet` |

**Cleaning and typing rules**

- **Money is stored as exact decimals** (Parquet DECIMAL with two decimal places), so totals can match report lines to the cent. The prototype stored money as floating-point numbers. We are replacing this.
- **A missing value stays null, never zero.** In the CarMax 2019-1 loan file for July 2022, 16,094 of 51,983 rows have no delinquency status, and every one of them is a loan with a zero balance. The prototype's reconciliation SQL counted a missing status as 0 days late. We are removing this, so that a missing status on a loan that still has a balance is caught by the audit instead of being counted as paid on time.
- **Only loans with a balance count toward late measures.** In the same July file, 32,615 of the 51,983 rows have a balance above zero.
- **Text codes are kept, not dropped.** If a numeric field holds a text code instead of a number, the code goes into a separate text column. The prototype turned such values into null.
- **Every row carries its trust, period and accession number**, so every loan-performance number can be traced back to its file.

**Feature engineering**

Our features are the measures that the screens show and the claim checker tests. Athena computes them with SQL, and DuckDB runs the same SQL locally and in tests:

- **Late-loan count and late balance** in each bucket: 31 to 60, 61 to 90, 91 to 120 and more than 120 days late, plus their total.
- **Late share:** late balance divided by pool balance, the way the servicer report calculates it. A share of loan *accounts* would be a different measure with its own definition.
- **Pool balance**, which we compare with the report. Reconciling the number of loans with a balance against the report is pending (#58).
- **Month-to-month movement,** found by matching loan IDs across two months. For CarMax 2019-1, from June to July 2022, 376 loans became late and 372 stopped being late: 290 caught up on payments and 82 left the pool. That is why the late count rose by only 4, from 1,331 to 1,335.

The final delivery commits to three measures: the late-loan count, the late balance and the late share. The other measures are computed in the same run and used as evidence for claims, for example "most late loans this month were newly late".

**Embedding generation**

The final delivery does not generate embeddings. Measure definitions are few and reviewed, so the agent looks them up directly by trust and measure, which is exact and costs nothing. Evaluation (5.7) may show that semantic search finds the right field note more often than direct lookup. Only then will the batch job split each Exhibit 103 file into passages, embed each passage once per filing version and store the vectors in Chroma, tagged with trust and version. A passage is embedded again only when its filing changes (a new SHA-256 fingerprint), so the cost of embeddings does not grow with daily runs.

### 5.5 LLM integration strategy

The model is used only where the problem is language. Memo sentences and analyst questions can be written in many ways, and the same words can mean different measures. For example, "delinquency increased" can mean more late loans, a larger late balance or a larger late share. Code cannot reliably map every wording to the right measure. Everything after that mapping is done by code: Python and SQL compute every number, Python decides every verdict, and only a reviewer approves a memo.

**What the model does, and what code does next**

| Task | Why code alone is not enough | What the model returns | What code does next |
| --- | --- | --- | --- |
| Map a memo sentence to a measure, when the rules cannot | Analysts phrase the same claim many ways ("more borrowers fell behind", "delinquency rose") | A structured claim: measure, unit, months, direction, value, and the exact words it relied on | Pydantic checks the structure, then Python compares the claim with the evidence (Diagram 7) |
| Answer a plain-English data question (Ask the Data) | The question has to be turned into a correct query on our tables | One SQL query on the approved views | The sqlglot guard checks the query, Athena runs it, and the result is shown with the SQL and sources (Diagram 5) |
| Ask for clarification | Some sentences leave out the trust or the months | A clarifying question to the analyst | No check runs until the analyst answers |
| Answer a follow-up question about a selected claim | Reviewers ask "why is this ambiguous?" in their own words | A short answer that cites evidence IDs | Every number in the answer must match the cited evidence, or the answer is blocked (5.6) |
| Propose a definition from filing text | Lenders describe their measures in prose | A draft definition with a quoted citation | A person must approve it before it is used anywhere |

Suggested wording for an ambiguous claim is filled in from a template with the measured values, for example "four more loans were over 30 days late, but their balance fell by $415,179.38". The model never writes the numbers in it.

**Prompt design**

- **Short fixed instructions.** Each task has its own instruction text. It states the task, the list of approved measures, the output format and four rules: never calculate a number, never invent a measure, ask when the sentence is unclear, and return "insufficient evidence" when unsure.
- **Only the needed context.** A call receives the selected sentence, the trust and months of the memo, the reviewed definitions for the measures involved and, for Ask the Data, the approved view schemas with column descriptions. It never receives raw loan rows.
- **Structured output.** The model's answer must follow a JSON schema generated from our Pydantic models, requested through the SDK's structured-output call (`messages.parse`), and is validated again by Pydantic before any code uses it. No temperature or other sampling setting is sent, because the budgeting reference model, Claude Haiku 5.5, accepts only the default values.
- **Examples from the development set only.** A few labeled examples, such as the CarMax July 2022 sentence, are included in the instructions. They come from the development part of the labeled set, never from the held-out test part (5.7).
- **Versioned prompts.** Each prompt has a version ID, stored with every call, so each evaluation result is tied to the exact prompt that produced it.

**Retrieval (RAG)**

The model answers from retrieved records, not from its own memory. Retrieval in the final delivery is a direct lookup: `get_definition` returns the reviewed definition for one trust and measure, with its source line and version, and `get_evidence` returns the formula, inputs and filing link for one value. This is exact and costs nothing. A vector database (Chroma) is added only if evaluation shows that semantic search finds the right Exhibit 103 passage more often than direct lookup (5.4).

**Agentic workflow**

The agent is a plain Python loop. The model chooses a tool, our code runs it, the result goes back to the model, and the loop ends when the model returns a structured answer or a clarifying question. All four tools are read-only:

| Tool | Input | Returns | Reads from |
| --- | --- | --- | --- |
| `get_measures` | Trust, measure, months | Values with their status and evidence IDs | `measures` table |
| `get_evidence` | Evidence ID | Formula, input values, report line, filing link, status | `evidence` table |
| `get_definition` | Trust, measure | Reviewed definition, version, citation | `definitions` table |
| `run_guarded_sql` | One SQL query | Result rows, or the reason the query was blocked | Approved read-only views, through the sqlglot guard and Athena |

An agent is used, rather than one fixed prompt, because the steps differ by case. A sentence about a share needs the definition and two months of measures. A question that leaves out the months needs a clarifying question first. The loop stays short and bounded. Our starting limits are 4 tool calls, 3 model calls and 30 seconds per claim or question, plus the token caps in §10. We will tune these limits during evaluation.

**API usage pattern**

- Only the api container calls the model, through the provider's official Python SDK. The API key is stored as a server secret and never reaches the browser.
- Rules run first. Only claims the rules cannot map, and Ask the Data questions, reach the model.
- Each call has a timeout and at most one retry for a temporary error. After that, the fallback in 5.6 applies.
- Every call is logged with model ID, prompt version, input and output tokens, latency, cost, retries and the reason for any fallback (§10).
- The same sentence or question, on the same data version and prompt version, reuses the saved validated result instead of calling the model again.
- LiteLLM is used only in evaluation, to run the same test set against several candidate models. We choose the model with the best accuracy, then compare cost and latency. Claude Haiku 5.5 is our budgeting reference.

### 5.6 Guardrails and fallbacks

Code decides; the model only reads language. Every number, verdict and approval comes from Python, SQL or a person, and each layer has its own check so that one failure cannot pass bad data or an unchecked answer to the reviewer.

**Guardrails at each point**

| Point | Guardrail | If it trips |
| --- | --- | --- |
| Data coming in | Audits before any calculation: the loan file covers the report's collection period, no duplicate loan IDs, required fields present, corrected filings used when they exist | The trust-month is held with a reason and never published; missing values stay null, never zero |
| Published measures | A measure is shown as verified only if it matches its report line under the [validation spec](docs/validation_spec.md); a rate needs all its inputs verified; trusts with different definitions cannot be compared | The dashboard can show both values with their status. The verified views used for SQL answers and memo checks exclude the unmatched measure and any derived measure that depends on it. A claim about a reported value can cite the filing with that source clearly labeled |
| User input | Only supported trusts, periods and measures; length limit; a per-user limit on requests per minute; requests for investment advice, bond prices or predictions are refused; input that matches a blocked-word list is rejected, and the model provider's own safety filters stay on | A clear limitation is returned with no model call |
| What the model sees | Only the selected sentence, the reviewed definitions it needs and the approved view schema. No raw loan rows, no credentials, no other users' memos. Memo text and filing text are passed as data in marked fields and are never followed as instructions | Anything outside these inputs is not sent |
| What the model can do | Read-only tools only. It cannot write SQL that changes data, edit a memo, change a status or approve anything | An attempt to call any other action is rejected and logged |
| Generated SQL | sqlglot allows only a single SELECT on approved views and columns, with a row limit; a read-only database role; an Athena workgroup scan limit | The query is blocked; one repair attempt, then a clear limitation |
| Model output | Pydantic schema for every answer: the measure must be an approved one, the unit and direction must be allowed values, the months must exist in our data, values are decimals, and quoted words must appear exactly in the memo sentence; every number must come from a tool result for the same trust, period, measure and unit; every evidence ID must exist; a citation counts only if trust, period, measure, unit and direction all match | One repair attempt; otherwise the claim is marked insufficient evidence and the rejected answer is not shown |
| Answer content | Answers stay on the selected claim or question: no investment advice, no fraud allegations, no numbers that are not in the evidence; a possible cause is labeled as a hypothesis | The answer is withheld and replaced with a limitation |
| Cost and time | Cumulative token caps per claim or question, including all model calls, retries and repairs (8,000 in / 1,000 out per claim, 10,000 in / 1,000 out per question, §10), a limit on model calls and retries, a time limit per request, and a daily model budget; every call is logged with model, tokens, cost and latency | Model calls stop and the rules-based checks continue |
| Approval | Only a reviewer can approve a memo version; editing a material claim cancels its approval; sentences the tool cannot check are labeled for manual review, never marked verified; an ambiguous claim stays open until the analyst accepts the suggested wording or rewrites it; a definition proposed from filing text is used only after a person approves it | Export is allowed only for an approved version |

**Where each required layer is**

- **Input moderation:** the "User input" and "What the model sees" rows. Off-topic, oversized or abusive input is stopped before any model call.
- **Output validation and schema enforcement:** Pydantic models in the "Model output" row, and the sqlglot guard in the "Generated SQL" row.
- **Hallucination detection:** every number in an answer must equal a value returned by a tool for the same trust, period, measure and unit, and every evidence ID must exist ("Model output" and "Answer content" rows). An answer that fails is never shown.
- **Toxicity:** analyst memos are professional text, so we do not build a toxicity model. The blocked-word list and the provider's safety filters cover it ("User input" row).
- **Human approval:** the "Approval" row and Diagram 8.
- **Fallbacks:** the table below.

**Fallbacks when a part fails**

| What fails | What the user sees | What still works |
| --- | --- | --- |
| Model is down, slow or over budget | "Explanation unavailable" for the affected claim; the claim is labeled for manual review | Rules-based claim checks, all evidence panels, the Dashboard, approvals and Word export |
| A token, call or time limit is reached | The part that finished, clearly labeled as partial | All other claims, evidence panels and screens |
| Model returns an invalid or unsupported answer | Insufficient evidence for that claim, with the reason | Every other claim and screen |
| Ask the Data cannot produce a safe query | A clear limitation and a link to the Dashboard measures | The Dashboard and Memo Review |
| Athena is unavailable or hits its scan limit | Saved measures and evidence from the last successful publication, with their date | Dashboard loan-performance numbers, evidence clicks and claim checks read prepared records in S3 |
| An EDGAR check or evidence publication fails | The dashboard shows the date of the last successful data check | The app serves the last published evidence while the watcher retries. Repeated watcher failures can trigger a CloudWatch alarm and SNS notification |
| A trust-month fails its audits | That month shows as held with its reason | Every other month |
| Word export fails | An error message; the approved version stays saved | The export can be retried without re-approval |
| SEC EDGAR is down or rate-limits our requests | Nothing changes for the user; the last update date stays visible | The downloader waits and retries with growing pauses, stays under 8 requests per second, and resumes from the manifest without downloading files twice |
| The whole pipeline is down for more than a day | A "data may be out of date" warning with the last update date on every screen | All previously published measures, evidence, claim checks and approvals; CloudWatch alerts the team by SNS; a manual backfill command catches up the missed days once it is fixed |
| The app or the EC2 host goes down | The app is unavailable until it restarts | Containers restart automatically; if the host fails, the same Docker Hub images are redeployed by GitHub Actions; filings, Parquet and evidence in S3 are not affected |
| A new release breaks the app | The previous working version, after rollback | Every image is versioned on Docker Hub, so the previous version can be redeployed in one step; tests in §5.7 must pass before any deploy |
| Amazon S3 is unavailable | Saved loan-performance numbers and evidence cannot load; a clear error instead of empty or zero values | Nothing is published from incomplete data; the pipeline stops and retries the affected trust-months later |
| The memo store fails | Memos cannot be saved or approved until it is restored; no approval is shown that was not saved | The store is backed up daily to S3, and an approval is confirmed to the reviewer only after it is written |
| A corrected filing changes a loan-performance number after a memo was approved | Recheck the affected claims against the new evidence | Measures are republished from the corrected filing. The manifest retains earlier accessions. Automatic reopening of an approved memo after a correction is unverified. |

Each guardrail and fallback is tested in §5.7 (stages 3, 6, 7, 8 and 9), including a slow model, a failing model, an invalid answer, an unsafe query and a correct number from the wrong month.

### 5.7 Evaluation and testing

Every stage is tested against answers we worked out **before** running the code, never against the system's own output. Each check has a fixed pass rule, and a failure stops the release.

**What our prototype has already shown**

- **Conversion.** Our gold check re-downloaded 5 loan files: one month from each of the 4 lenders, plus CarMax July 2022. Each file's SHA-256 fingerprint matched the one recorded at first download. A separate reader went through the original XML and compared every field of every loan with the stored Parquet: **292,254 loans and 15,864,828 values, with 0 mismatches**.
- **Matching.** For CarMax 2019-1, June and July 2022, our loan-file totals match the servicer report's late-loan lines 74a–e to the cent. For example, July has 835 loans 31 to 60 days late with a balance of $8,500,588.72, the same as the report.
- **Our checks catch our own errors.** The month check held 5 months where our prototype paired a report with the wrong month's loan file. The bug was ours, and the check found it.
- **Tests.** The prototype has 17 automated tests (pytest), and all 17 pass. They cover parsing a sample SEC loan file, safe file writing, reading report numbers and labels, the matching rules (including rejecting an equal number found in the wrong place and a wrong-month file), request spacing for SEC limits, and month numbering.
- **Reproducibility.** Every processed month records the rules version, a fingerprint of the code and the run ID, so any result can be traced to the code that produced it.

**Test data we build first**

| Test set | What it contains | Used for |
| --- | --- | --- |
| Hand-recorded certificate values | CarMax 2019-1 June and July 2022, lines 5, 6 and 74a–f, typed by hand from the two filings and checked by a second person | Report extraction, measures and verdicts |
| Expected measures | Late count 1,331 → 1,335; late balance $14,433,950.26 → $14,018,770.88 (−$415,179.38); late-balance share 5.7598% → 5.9794% (ending pool balance $250,598,410.03 → $234,449,903.54) | Measure and claim tests |
| Synthetic loan files | Small hand-made XML files, each with one planted problem: duplicate loan ID, missing balance, missing days late, missing date, wrong month, amount in brackets, empty file | Audit and hold rules ([validation spec](docs/validation_spec.md)) |
| Labeled claim set | About 60 memo sentences, each labeled by hand as supported, contradicted, ambiguous or insufficient evidence: wrong direction, wrong month, wrong unit, mixed measures, and a correct number from the wrong month. A held-out part is never used while building | Agent and rules evaluation |
| Text-to-SQL question set | About 40 plain-English questions, each with a hand-written SQL query and its known result, run on a fixed sample database (the CarMax Parquet files plus synthetic rows) | Ask the Data evaluation |
| Comparison memos | Pairs of similar memos with planted errors and correct sentences | Reviewer test |

**What we test at each stage**

| Stage | What we check | How | Pass rule | Owner |
| --- | --- | --- | --- | --- |
| 1. Download | Every file in the manifest exists, has the right size and SHA-256 fingerprint, and comes from the right accession; a rerun downloads nothing twice | pytest on the manifest | All files match; no duplicates | Guna |
| 2. XML to Parquet | Same number of loans; same unique loan IDs; same count of missing values per field; 50 random loans compared field by field; total balances recalculated from the XML with exact decimals | A separate Python script reads the XML directly and compares it with the Parquet files | Every count, sampled field and total matches exactly | Guna, checked by Dhruvi |
| 3. Audits | Each synthetic file triggers the right hold: duplicate ID, missing value, wrong month, empty file | pytest with the synthetic files | Every planted problem is held with the right reason; nothing becomes zero | Guna, Dhruvi |
| 4. Report extraction | Parsed amounts, counts, dates and line numbers equal the hand-recorded certificate values | pytest | 100% match, including signs and cents | Guna, checked by Dhruvi |
| 5. Measures and matching | Late count, late balance and late-balance share calculated from Parquet equal the expected values; each is then compared with its report line | The same SQL runs in DuckDB on every push and in the deployed Athena before each release | **Count:** equal as whole numbers. **Balance:** equal to the cent, or within $2 only when the report prints whole dollars and the reported amount is at least $1,000 ([validation spec](docs/validation_spec.md)). **Share:** equal at the filing's printed precision (four decimal places for CarMax, e.g. 5.9794%). A known-match case fails the test if any value differs; a deliberately mismatched case must be held with the expected reason | Dhruvi |
| 6. Data contracts | Evidence records, API requests and responses, and model outputs have the right fields and types | Pydantic models; pytest sends valid and invalid examples | Valid examples pass; invalid ones are rejected with a clear error | All |
| 7. Claim verdicts | Each labeled sentence gets the right verdict; the agent is compared with the rules-only baseline | pytest with a mocked model on every push; live model runs on the held-out set as one batch | ≥ 90% correct verdicts; 0 claims marked supported without matching evidence | Shravya, labels by Dhruvi |
| 8. Ask the Data | Each test question returns the same result as its hand-written SQL; unsafe queries are blocked | Results compared row by row; guard tests try UPDATE, DROP, two statements, unapproved tables and no row limit | ≥ 85% correct answers; 0 unsafe queries run | Shravya |
| 9. Model limits | Call, token, time and cost caps stop the model; a timeout or provider error returns a clear limitation | pytest with a mocked model that is slow, fails or returns bad output | Every cap holds; no unchecked answer is shown | Shravya |
| 10. API | Every endpoint in 5.3 returns the right status and data; editing an approved claim cancels its approval | pytest with the FastAPI test client | All endpoint tests pass | Sai Lokesh |
| 11. User interface | A reviewer can open the evidence for a loan-performance number, see a flagged claim, approve a version and export it | Written checklist run by a teammate who did not build the screen, before each release | Every step on the checklist works | Sai Lokesh |
| 12. Word export | The exported memo is the approved version, every loan-performance number is present, and every filing link opens the right SEC page | pytest reads the file back with python-docx and checks each link | Text matches the approved version; all links work | Sai Lokesh |
| 13. Infrastructure | Containers start from a clean deployment, a scheduled 15-minute EDGAR check completes, and a test failure sends an alert | GitHub Actions deploy, health check endpoint, deliberate failure | App and pipeline healthy; SNS email received | Sai Lokesh, Guna |
| 14. End to end | One run from filing to Word export on the CarMax case: the July sentence is flagged as ambiguous, corrected, approved and exported | Scripted run of the whole path | Every step gives the expected result | All |
| 15. Reviewer test | Reviewers check comparable memos by hand and with the tool | Timed sessions with planted errors | We report missed errors, false alarms, minutes per memo and sample size | Dhruvi |

**How the AI is graded**

- **Automatic grader.** The model returns structured fields, so a Python script compares each field (measure, unit, months, direction, value) and the verdict with the hand label. No language model grades another model.
- **Held-out wording.** About one third of the labeled claims are used while writing prompts. The other two thirds use different wording and are never shown to the prompt writers. All reported accuracy comes from this held-out part.
- **Rules baseline.** The same held-out claims are run with rules only. The model stays only if it beats the rules on unseen wording.
- **Repeated runs.** Each live evaluation runs three times, and we report the average and the worst run.
- **Model choice.** The same sets are run on several candidate models through LiteLLM. We pick on accuracy first, then cost and latency.
- **Follow-up answers.** Each is scored with a short rubric: it cites evidence, every number matches the evidence, and it makes no unsupported statement.
- **Attack set for Ask the Data.** Besides the guard tests in stage 8, questions ask the agent to show the database schema, query tables outside the approved views, scan far too much data, or follow instructions hidden in the question. Every one must be blocked.

**When the tests run**

- **On every push** (GitHub Actions): stages 1–6, 8's guard tests, 9 and 10, with a mocked model, so they are fast, free and need no AWS account.
- **After the tests pass on `main`:** Docker images are built, pushed to Docker Hub and deployed to EC2 through the OIDC role (Diagram 3). Nothing is deployed from a failing commit.
- **Before each release:** an Athena check, in which a fixed fixture is run through the deployed Athena queries and its counts, balances and shares are compared with the hand-recorded expected values using the stage 5 pass rules, so differences between DuckDB and Athena in SQL behavior, decimal precision or Parquet types are caught; live model runs for stages 7 and 8 on the held-out sets; the interface checklist; the Word export check; and the deploy test.
- **Before the code freeze (December 15):** the end-to-end run and the reviewer test. Results go into §9 with their sample sizes.
- **Live model runs** cost money, so a person starts them as a separate GitHub Actions workflow. Results are saved in the repository with the prompt version and model ID.

**Metrics**

| Metric | How we measure it | Target |
| --- | --- | --- |
| Accuracy | The pass rules above: verdicts, Ask the Data answers, conversion and report extraction | As in §9.1: at least 90% correct verdicts, at least 85% Ask the Data, 100% conversion and extraction |
| Latency | Time per request from the API logs, reported as median and 95th percentile | Dashboard clicks under 1 second. A claim check under 10 seconds and an Ask the Data answer under 15 seconds, at the 95th percentile |
| Cost | Token and cost log per claim, per question and per memo, plus AWS billing | Within the caps in §10 |
| Throughput | Trust-months converted per hour and loan rows per second in the daily batch on EC2. Claims checked per minute in the evaluation | Measured on AWS and reported. A new filing published within 1 day |

### 5.8 Proof of concept (data prototyping)

- **Filing ingestion.** The [data notebook](notebooks/proof_of_concept.ipynb) demonstrates SEC filing ingestion, XML parsing and reconciliation. Its [saved manifest](notebooks/outputs/manifest.json) and [check records](notebooks/outputs/check_records.json) document the earlier proposal run.
- **Conversion audit.** The [CarMax memo demo notebook](notebooks/memo_review_demo.ipynb) records 51,983 XML rows in each of the June and July 2022 loan files. Saved outputs show matching Parquet row counts and loan IDs, zero duplicate IDs, field-by-field agreement on five sampled loans per month, and equal XML and Parquet ending-balance totals. Missing days-late values were found on 15,272 June rows and 16,094 July rows. None had a positive outstanding balance.
- **Reconciliation and claim review.** Loan-level late counts and balances match the servicer certificates for both months. Ending pool balances differ in both months, and July's recalculated share is 5.9790% versus 5.9794% reported. The demo uses the published shares when it evaluates a claim about the filings. Under the planned validation rule, the loan-derived rate cannot be marked verified while its denominator is unreconciled. The notebook flags the broad July claim as ambiguous and traces the late-balance decrease of $415,179.38 to both reports.
- **Small AI and SQL demonstration.** Saved results show 8 of 9 claims classified correctly by rules and 9 of 9 with one model fallback. One generated query in local DuckDB reproduced the hand-written result for the late-balance change. These are saved prototype results. The held-out evaluation and AWS tests are planned in §5.7.

The December 14 audit follow-ups remain tracked in #46. The coverage and partition descriptions above reflect the audited dataset. The Santander 2020-4 July 2024 hold and the detailed breakdown of audit exceptions remain open. The four deferred data features are tracked in #58.

## 6. Project plan and timeline

### 6.1 Milestones

| Milestone | What is delivered | Owner | Done when |
| --- | --- | --- | --- |
| M0 Proposal frozen | Revised README, notebook and CarMax worked example on the frozen submission branch or commit agreed by the team | All | Branch frozen and every link opens |
| M1 Shared contracts | Evidence record format (measure, inputs, formula, report line, status); definitions for late count, late balance and late-balance share; matching rule; memo store chosen (SQLite or PostgreSQL) | Dhruvi (definitions), Sai Lokesh (store), all agree | Sample evidence record for CarMax June–July committed and used by every component |
| M2 Data pipeline for the final delivery | Daily filing check, download with manifest, pairing by collection period, parallel XML-to-Parquet, audits, conversion check against source XML | Guna | Record counts, sampled loan IDs, dates and balances match the source XML; amended filings handled |
| M3 Agent and Ask the Data | Three evidence tools, guarded text-to-SQL tool, rules-first claim mapping, sqlglot guard, Athena scan limit, Pydantic outputs, model limits | Shravya | CarMax claims return the expected verdicts; guard tests block every non-SELECT or out-of-scope query |
| M4 Reviewer app | FastAPI endpoints, React Dashboard, Ask the Data and Memo Review screens, versioned approval, Word export | Sai Lokesh | A reviewer opens the evidence for a loan-performance number, approves a memo version and exports it with working filing links |
| M5 Cloud deployment | S3, Glue, Athena, EC2 with Docker Compose, Docker Hub images, GitHub Actions, CloudWatch and SNS | Sai Lokesh, Guna | Pipeline and app run on AWS from a clean deploy; a forced failure sends an alert |
| M6 First complete case | Filing → Parquet → measures → claim check → review → Word export | All | The ambiguous July sentence is flagged, corrected, approved and exported. The dashboard and a plain-English question return the same expected measures for a supported cross-trust comparison |
| M7 Evaluation | Labeled claim set, AI vs rules comparison, text-to-SQL question set, manual vs assisted reviewer test, cost log | Dhruvi, Shravya | Results recorded with sample sizes |
| M8 Code freeze | Fixes only | All | Tests pass on the frozen commit |
| M9 Final delivery | Codelab, video, README results, cost report | All | Submitted December 18 |

The core dashboard will compare at least two trusts using compatible measures. CarMax June–July is the worked example. Confirm the second trust and its reporting periods at M1. Additional trusts, months beyond the agreed coverage, and semantic search are optional after M6.

### 6.2 Timeline

| Milestone | Dec 6 | Dec 7–8 | Dec 9–10 | Dec 11–12 | Dec 13–14 | Dec 15 | Dec 16–18 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M0 Proposal frozen | ■ | | | | | | |
| M1 Shared contracts | | ■ | | | | | |
| M2 Data pipeline | | ■ | ■ | | | | |
| M3 Agent and Ask the Data | | ■ | ■ | ■ | | | |
| M4 Reviewer app | | ■ | ■ | ■ | | | |
| M5 Cloud deployment | | | ■ | ■ | | | |
| M6 First complete case | | | | ■ | | | |
| M7 Evaluation | | | | ■ | ■ | | |
| M8 Code freeze | | | | | | ■ | |
| M9 Final delivery | | | | | | | ■ |

The timeline uses December 18, the date listed in the assignment header. The timeline rubric also mentions December 19, so confirm the submission deadline with the professor.

Estimated effort: Guna 15–20 h, Dhruvi 14–19 h, Shravya 14–20 h, Sai Lokesh 15–20 h, shared integration and testing 7–11 h (65–90 person-hours). Each owner logs actual hours, and we re-estimate at M1.

## 7. Team roles and responsibilities

| Member | Project role | Primary responsibility |
| --- | --- | --- |
| Sai Lokesh Reddy Nandavarapu | Application and Cloud Integration Engineer | Analyst and reviewer application, evidence API, Word export, AWS deployment, Docker and GitHub Actions |
| Sai Gunavardhan | Data Engineer | Proof-of-concept notebook, SEC filing ingestion, XML-to-Parquet processing and source tracking |
| Dhruvi Mehta | Analytics and Validation Engineer | Metric definitions, reconciliation rules, independent validation and reviewer evaluation |
| Shravya Ushake | AI Engineer | Claim interpretation, evidence retrieval, Ask the Data, generated SQL validation, AI evaluation and team Codelab assembly |

## 8. Risks and mitigation

### 8.1 Potential risks

The main risks are incorrect or stale filing data, unsupported answers, unsafe or expensive queries, stale memo approvals, and delays in delivery or evaluation.

### 8.2 Mitigation strategies

| Risk | How we detect it | What we do | Owner |
| --- | --- | --- | --- |
| XML-to-Parquet conversion drops or changes values | Record counts, unique IDs, totals and field-by-field checks on sampled loans against the source XML | Hold the trust-month, fix the parser and rerun it alone | Guna |
| Wrong month or wrong filing version | Compare collection period, filing date and accession number; check for 10-D/A and ABS-EE/A | Use the corrected version and record which one was used; hold months that cannot be paired | Guna |
| Missing or duplicate loan records produce a believable total | Audit nulls and duplicate IDs before any sum | Mark the measure held or unavailable, never zero | Guna, Dhruvi |
| A claim means a different measure from the one checked (count, dollars or share) | Rules or the agent map the sentence to one approved measure | Return ambiguous with the possible meanings and suggested wording | Shravya |
| A correct-looking number belongs to the wrong trust, month or measure | Verdict checks trust, period, measure, unit and direction together | Return contradicted or insufficient evidence | Shravya, Dhruvi |
| Generated SQL is wrong, too expensive or tries to change data | sqlglot guard (single SELECT, approved views and columns, row limit), read-only role, Athena workgroup scan limit; answers compared with hand-written SQL | Block the query, allow one repair attempt, then return a clear limitation | Shravya |
| Two trusts compared under different definitions | Definition check before any comparison | Block the comparison and explain why | Dhruvi, Sai Lokesh |
| Model error, timeout or cost overrun | Per-call log of tokens, cost and latency; caps per claim and per question | Stop model calls and return a limitation; evidence and rules-based checks still work | Shravya |
| An edited claim keeps an old approval | Approval stored with the memo version | Any edit to a material claim cancels approval | Sai Lokesh |
| Daily pipeline fails or misses a new filing | Pipeline logs record failures. The daily report of expected missing periods is pending (#58). CloudWatch and SNS monitoring is tracked in #25. | Retry the failed trust-month; the app shows when data was last updated | Guna, Sai Lokesh |
| Too much scope for the time left | Progress checked at M1 and M6 | Cut optional additional trusts, months and semantic search first | All |
| Reviewer test lacks outside participants | Track sign-ups by M6 | Run with teammates as a feasibility test and say so | Dhruvi |

## 9. Expected outcomes and metrics

### 9.1 KPIs

Every target number in this table is a goal until we measure it, and results will be reported with their sample sizes.

| KPI | Measured as | Target |
| --- | --- | --- |
| Conversion accuracy | Sampled loan fields matching the source XML ÷ fields checked | 100% |
| Report extraction accuracy | Extracted amounts, dates and line numbers matching hand-recorded values ÷ values checked | 100% |
| Claim verdict accuracy | Correct verdicts ÷ held-out labeled claims, reported separately for the agent and the rules baseline | ≥ 90% |
| Unsupported approvals | Claims shown as supported without matching evidence | 0 |
| Ask the Data accuracy | Answers matching hand-written SQL results ÷ test questions | ≥ 85% |
| Unsafe queries executed | Generated queries that are not a single SELECT on approved views, or exceed limits, and still run | 0 |
| Evidence traceability | Displayed loan-performance numbers that open their formula and filing line ÷ loan-performance numbers displayed | 100% |
| Data freshness | Days between a new filing appearing on EDGAR and its measures being published | ≤ 1 day |
| Reviewer test | Missed errors, false alarms and minutes per correctly reviewed memo, manual vs with the tool | Fewer missed errors without more time |
**Cost measurement.** Report model cost and an allocated share of AWS costs per reviewed memo. Report developer effort separately.

### 9.2 Expected benefits

- **Analyst:** compare trusts, ask follow-up questions, and carry the figures and filing references into a draft memo.
- **Reviewer:** each claim opens its formula, inputs and filing line, so approval does not require redoing the arithmetic with two filings open.
- **Reader:** the exported memo states which measure it uses and links to the source filings.
- **What we cannot claim yet:** that analysts would pay for this or that it saves time at scale. The reviewer test is our first evidence either way.

### 9.3 Results measured before the code freeze (December 15)

These are first measurements, each with its sample size. None of them should be read as more than it shows.

**Reviewer test (5.7, row 15).** Two comparable memos about CarMax 2019-1 in June and July 2022 (`validation/samples/reviewer_memos.json`). Each memo has 8 sentences: 5 correct and 3 planted errors (a wrong month, a wrong direction and a typo). Each reviewer checked one memo by hand against the SEC filings and the other memo with the claim checker's output, and the order alternated between the two reviewers. Sessions were timed. Results are in `validation/samples/reviewer_results.csv` and scored with `python -m validation.reviewer_test score`.

| Mode | Sessions | Reviewers | Missed errors | False alarms | Minutes per memo (mean) |
| --- | ---: | ---: | ---: | ---: | ---: |
| By hand | 2 | 2 | 2 of 6 | 0 of 10 correct sentences | 5.15 |
| With the tool | 2 | 2 | 0 of 6 | 0 of 10 correct sentences | 3.25 |

- With the tool, both reviewers found all 3 planted errors. By hand, one reviewer found all 3 (memo B, 5.5 minutes) and one found 1 of 3 (memo A, 4.8 minutes): the wrong direction (A6) and the typo (A8) were missed.
- No reviewer flagged a correct sentence in either mode.
- Each reviewer was faster with the tool (5.5 → 4.0 and 4.8 → 2.5 minutes).

**The claim checker on its own, on the same 16 sentences** (rules only, no model; evidence run `20261212T190355Z`, rules `rules-v2.e6`): 16 of 16 correct verdicts. All 6 planted errors were contradicted with a suggested correction, and all 10 correct sentences were supported. An earlier wording of A2, "That is four more late loans than at the end of June", got *insufficient evidence*. The checker reads one sentence at a time, so it took "That" to mean June and compared June with May, a month held for CarMax. A2 was reworded to name both months before any session. A sentence that points back to an earlier sentence is a known limitation.

**Limits of these results.**
- The sample is two reviewers, both team members who know the data.
- The test covers one trust and two months, with 6 planted errors in total.
- Each reviewer saw both memos, so the second memo may have been easier. The order alternated, so the tool did not always get the second turn.
- This is a first signal, not proof that the tool saves time at scale (9.2).
- The tool gives verdicts only from verified records. A held month, such as a CarMax month with late loans below $0, gives *insufficient evidence*, never a verdict.

**Athena check (5.7, "Before each release").** The fixed fixture (`athena/`) has 2 trust-months and 19 loans, with day-30 and day-31 loans, every group edge, $0 and below-$0 balances, loans that left the pool, 8 decimals and empty fields. In DuckDB (laptop and CI) it gives every hand-recorded count, balance and share exactly, and the same numbers as `pipeline/evidence.py`. On December 17 the same SQL ran in Amazon Athena (engine v3, workgroup `rtl-loan-tape`) on the real CarMax 2019-1 loan table (`rtl_analytics.loan_month_v2`), with one added line to select the trust. It returned all 49 months (January 2019 to January 2023) in 1.9 seconds, scanning 20.32 MB. Every one of 735 values (loan rows, late count, late balance, the 4 day groups, late loans below $0, empty fields and the loan-file pool balance) equals the pipeline's evidence file (run `20261214T160217Z`), with no differences (`validation/samples/athena/`, checked with `python -m athena.compare_real`). June and July 2022 also equal the servicer reports: 1,331 and 1,335 late loans, $14,433,950.26 and $14,018,770.88. The fixture itself was not run in Athena, because the deployed policy is read-only and cannot create a table; its traps are covered by DuckDB on every push.

**Comparing lenders.** Each lender decides differently when a short payment counts as missed (`data/reference/trust_late_rules.csv`):
- CarMax: more than $50 short.
- AmeriCredit: less than 90% paid.
- Santander: "the required portion", amount not stated.
- Ally: not stated.

Within one lender, our numbers mean what its report means. Across lenders, "late" is not exactly the same thing.

## 10. Token and cost report

**Total tokens consumed.** Every model call logs model ID, input and output tokens, retries, latency, cost and the reason for any fallback. We report totals per reviewed memo, per Ask the Data question and for the full evaluation. Totals and per-item caps include all calls, retries and repair attempts.

**Cost drivers**
- Number of claims the rules cannot map, which go to the model
- Number of Ask the Data questions and repair attempts
- Tokens from definitions and view schemas sent with each call
- Athena data scanned by generated SQL and daily pipeline runs

**Zero-model paths:** rules-based claim mapping, all arithmetic, evidence clicks, Dashboard loan-performance numbers, approvals and Word export.

**Prompt optimization**
- Send only the selected sentence, the relevant reviewed definitions and the approved view schema, never raw loan rows
- Short fixed instructions, with input and output token caps per call
- Rules handle clear claims before any model call

**Caching and batching**
- Measures and evidence are computed in the daily batch and saved, so routine clicks read prepared records
- Repeated questions on the same data version reuse the validated answer
- The evaluation runs as one batch job

**Model estimate** (budgeting reference: Claude Haiku 5.5 at $0.10 per million input tokens and $0.50 per million output tokens; confirm before use)

| Use | Typical tokens (in / out) | Typical cost | Cap per item |
| --- | --- | --- | --- |
| Check one claim the rules cannot map | 3,000 / 500 | about $0.0006 | 8,000 / 1,000 tokens, about $0.0013 |
| One Ask the Data question | 4,000 / 300 | about $0.0006 | 10,000 / 1,000 tokens, about $0.0015 |

At the reference rates, one model evaluated on up to 60 claims and 40 questions over three runs costs about $0.41 at the cumulative caps. Report the cost separately for each candidate model and add them for the full evaluation total. We keep a $10 model reserve for tuning and retries.

**Developer effort.** The team estimates 65–90 person-hours across data engineering, AI, application development, deployment, integration and testing (§6.2). Track actual hours by task and owner. If labor needs a dollar estimate, multiply those hours by an agreed hourly rate and report it separately.

**AWS estimate** for December 6–18 (288 hours, us-east-1, list prices; storage, scans and logs are planning allowances, not measurements)

| Item | Assumption | USD |
| --- | --- | ---: |
| EC2 t3.medium | 288 h × $0.0416/h | 11.98 |
| Public IPv4 | 288 h × $0.005/h | 1.44 |
| EBS gp3 | 30 GiB for 12 days | 0.96 |
| S3 storage | 105 GB allowance (12-trust originals plus Parquet) for 12 days | 0.97 |
| Athena | 0.25 TB scanned, with a per-query workgroup scan limit | 1.25 |
| CloudWatch | 1 GB logs, 2 custom metrics, 4 alarms | 0.91 |
| S3 requests and SNS | Allowance | 0.14 |
| **Total** | | **about $17.65** |

**Combined service allowance.** Set aside $27.65 for the course run, consisting of approximately $17.65 for AWS and a $10 model reserve. Developer hours are tracked separately. The 105 GB S3 allowance is a budgeting scenario. Record actual EC2 uptime, storage retained, Athena bytes scanned and monitoring usage from AWS, and model charges from usage logs. Report pipeline wall-clock time and throughput separately from billed EC2 uptime, so batch time on the same host is counted only once.

## 11. Conclusion

Read the Loans will help credit analysts investigate changes across supported auto-loan trusts and turn their findings into memos reviewers can verify. An AWS pipeline will prepare shared measures from SEC filings. Analysts will use those measures to explore dashboard trends, ask questions through guarded, read-only SQL, and draft memos. Reviewers will trace claims to their calculations and filings before approving a Word export for the credit team.

The CarMax June–July 2022 example shows why this matters. More loans were late, but their outstanding balance fell. The right conclusion depends on which measure the analyst means. We will test whether the application answers questions accurately and helps reviewers reach correct decisions faster than reviewing the filings alone.

## 12. References

Use the CarMax certificates below to reproduce the worked example. The practitioner example supports the analyst workflow, and the vendor pages document existing tools.

**SEC filings for the CarMax Auto Owner Trust 2019-1 example:** [June 2022 servicer certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000038/a2019-1ex991071522.htm) · [July 2022 servicer certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm) · [Exhibit 103 field explanations](https://www.sec.gov/Archives/edgar/data/1762278/000125938019000004/exhibit103january2019.xml)

**SEC rules, forms and data access:** [Regulation AB II final rule (2014)](https://www.sec.gov/rules/final/2014/33-9638.pdf) · [Form ABS-EE](https://www.sec.gov/files/formabs-ee.pdf) · [Form 10-D](https://www.sec.gov/files/form10-d.pdf) · [SEC guidance on Form ABS-EE filings](https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations/information-form-abs-ee-filings) · [EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · [SEC developer resources and fair access](https://www.sec.gov/about/developer-resources)

**Existing products and practitioner evidence:** [CreditFlow loan-level product](https://creditflowresearch.com/us-abs-loan-level-data-on-edgar) · [dv01 surveillance](https://dv01.freshdesk.com/support/solutions/articles/42000068080-dv01-portfolio-surveillance) · [LoanTape pricing](https://loantapedata.com/pricing) · [CMD+RVL Receipts](https://cmdrvl.com/tools/receipts/) · [Practitioner example of using loan tapes for analyst work](https://www.linkedin.com/posts/matt-wong-cfa_structuredfinance-dataanalytics-autoloans-activity-7361997394311352320-0eaf)

**Pricing:** AWS [EC2](https://aws.amazon.com/ec2/pricing/on-demand/) · [EBS](https://aws.amazon.com/ebs/pricing/) · [S3](https://aws.amazon.com/s3/pricing/) · [Athena](https://aws.amazon.com/athena/pricing/) · [Glue](https://aws.amazon.com/glue/pricing/) · [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) · [Claude model pricing](https://platform.claude.com/docs/en/about-claude/pricing) · [Docker Hub usage limits](https://docs.docker.com/docker-hub/usage/)

**Technical documentation:** [Parquet](https://parquet.apache.org/docs/) · [PyArrow](https://arrow.apache.org/docs/python/) · [DuckDB](https://duckdb.org/docs/) · [Amazon EC2](https://docs.aws.amazon.com/ec2/) · [Amazon S3](https://docs.aws.amazon.com/s3/) · [AWS Glue](https://docs.aws.amazon.com/glue/) · [Amazon Athena](https://docs.aws.amazon.com/athena/) · [AWS IAM](https://docs.aws.amazon.com/iam/) · [Amazon CloudWatch](https://docs.aws.amazon.com/cloudwatch/) · [systemd timers](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html) · [FastAPI](https://fastapi.tiangolo.com/) · [React](https://react.dev/) · [python-docx](https://python-docx.readthedocs.io/) · [LiteLLM](https://docs.litellm.ai/) · [Pydantic](https://docs.pydantic.dev/) · [sqlglot](https://sqlglot.com/sqlglot.html) · [Chroma](https://docs.trychroma.com/) · [Docker Compose](https://docs.docker.com/compose/) · [GitHub Actions](https://docs.github.com/en/actions) · [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) · [pytest](https://docs.pytest.org/) · [GitHub Pages](https://pages.github.com/)

**Team documents:** [Proof-of-concept notebook](notebooks/proof_of_concept.ipynb) · [Validation specification](docs/validation_spec.md) · [Notebook review, December 4](docs/notebook_review_2026_12_04.md) · [Deployment decision](docs/deployment_decision.md)

## TA demo accounts

Open the [live app](https://app.readtheloans.me/) and select **Sign in**. Use email and password with the account for the role you want to test. Request the demo passwords through the private course submission channel.

| Role | Sign-in email | What to test |
| --- | --- | --- |
| Analyst | `nandavarapu.s+analyst@northeastern.edu` | Explore trust evidence and submit a credit memo for review. |
| Reviewer | `nandavarapu.s+reviewer@northeastern.edu` | Open an assigned memo, review evidence, and approve or request changes. |
| Viewer | `nandavarapu.s+viewer@northeastern.edu` | Browse trust evidence and read approved memos. |
