# Final project proposal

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

Our goal is to help credit analysts investigate changes across auto-loan trusts and help reviewers verify the resulting memo claims without retracing every figure by hand.

- **Data engineering.** Deliver a batch pipeline that checks SEC EDGAR every day for new filings and downloads loan records and servicer reports for the supported trusts. It checks reporting periods, missing fields and duplicate loan IDs, then saves the cleaned data as Parquet in S3. The pipeline calculates late-loan counts, balances and rates, compares them with the servicer’s figures where comparable, and publishes a shared dataset with each measure’s definition, calculation, filing reference and verification status.
- **Agentic analysis.** The agent uses guarded, read-only SQL to answer plain-English questions and checks memo wording against the same measures. It retrieves the lender’s filing definition when wording matters and flags claims that are unclear or compare measures with different definitions.
- **Cloud deployment.** Run the web app and Python pipeline with Docker Compose on one AWS EC2 instance. A systemd timer starts the daily check for new filings. Amazon S3 stores original filings, Parquet datasets and evidence. Glue Data Catalog defines the tables, and Athena queries the data in S3. GitHub Actions tests the code, publishes versioned images to Docker Hub and deploys them to EC2 using an AWS IAM role. CloudWatch collects app and pipeline logs and raises alarms for failures, with notifications through SNS.
- **User-facing application.** Deliver a React web app backed by a FastAPI API. The Dashboard lets analysts compare monthly trends across supported trusts and open the calculation and filing behind each figure. Ask the Data answers plain-English questions using guarded SQL over the same measures. Memo Review lets analysts write or draft a memo from selected figures, and reviewers can click claims to inspect their evidence, request edits, or approve the memo. Analysts can export the approved version to Word with filing references.

## 3. Project overview

### 3.1 Scope

1. **Collect.** A daily batch will check SEC EDGAR for new and corrected filings and download loan-level XML, servicer reports and available field definitions for the supported trusts. It will also load historical months on demand. Keep the original files in S3 and record the trust, reporting period and filing version, including amendments.
2. **Transform and validate.** Process trust-months in parallel and write typed loan records and reported figures to Parquet in S3. Check required fields, duplicate IDs and reporting periods. Verify the conversion by comparing record counts and selected loan IDs, dates and balances directly against the source XML.
3. **Publish measures and evidence.** Register the datasets in Glue and use Athena to calculate the count, balance and pool share of loans more than 30 days late. Compare each result with the corresponding report line where available. Save its definition, inputs, source and check status for all three screens. Each run will list which trust-months passed, failed or lacked comparable evidence; failed months can be retried individually.

4. **Use the results.** The AWS-hosted app will share the same measures and filing evidence across three screens:

   - **Dashboard.** Select a trust and month, follow trends, and compare trusts with compatible definitions. Click a figure to see its calculation, reported value, verification status and filing.
   - **Ask the Data.** Ask a question in plain English. The agent asks for clarification when needed or generates SQL. The backend validates the query, limits runtime and data scanned, and returns figures and sources from approved read-only views.
   - **Memo Review.** Write a memo or draft from selected figures. The app flags ambiguous or unsupported claims. Reviewers can inspect the evidence, ask a follow-up, and approve or return the memo for edits. Analysts can export the approved memo to Word with references.

5. **Evaluate the workflow.** Log query outcomes and model usage, compare answers with independently checked results, and measure review time and accuracy against manual review.

CarMax in June and July 2022 is our worked example. Bond pricing, trading recommendations and loss forecasts are outside the project.

### 3.2 Stakeholders and end users

## 4. Problem statement

### 4.1 Current challenges

### 4.2 Opportunities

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
| Analyst memo drafts | Text entered in the application | The sentences and figures that the reviewer must approve | The claims we check against the filings |

We access EDGAR within the [SEC’s fair-access rules](https://www.sec.gov/about/developer-resources), which allow at most 10 requests per second: our downloader declares a User-Agent, stays at 8 requests per second and records every file’s URL, size, SHA-256 fingerprint and download time in a manifest.

**Data volume.** The figures below come from our download manifest and the converted files.

| Scope | Volume |
| --- | --- |
| Already processed in our feasibility work: 12 trusts from 4 lenders (Santander, AmeriCredit, Ally, CarMax) | 599 monthly loan files totalling 97.2 GB of XML (about 162 MB per file); 29,658,785 loan-month records; 1,575 report and index files (0.47 GB); 2.19 GB after conversion to Parquet |
| Core demonstration for memo review | CarMax Auto Owner Trust 2019-1, June and July 2022 collection periods: two servicer certificates and two loan files of about 160 MB each |
| Final AWS pipeline | We will confirm how many trusts and months the deployed pipeline processes and how many have validated end-to-end claim support |

**Why this is big data.**

- **Volume:** 12 trusts already produce 97.2 GB of XML and 29.7 million loan-month records. One loan file is about 160 MB, too large for a spreadsheet and slow to parse in memory, and every additional trust adds a file each month.
- **Velocity:** each active trust files a new report and loan file every month, and corrected versions can arrive later, so the data keeps growing and must be rechecked. Our 12 trusts already include 6 corrected reports (10-D/A) and 1 corrected loan file (ABS-EE/A).
- **Variety:** one claim check needs XML loan records, lender-specific HTML reports, free-text field explanations, a JSON filing index and the analyst’s own sentence.
- **Veracity:** the same label can mean different things at different lenders, a report can be paired with the wrong month’s loan file, and a month can exist in two versions. Every figure must be traced to its source before a reviewer relies on it.

Converting the XML to columnar Parquet makes the data about 44 times smaller (97.2 GB to 2.19 GB), so it can be queried with SQL instead of parsing XML files one at a time.

### 5.2 Technology stack

| Layer | Choice | Why |
| --- | --- | --- |
| Cloud | AWS | One account covers storage, SQL, compute, access control and logs |
| Storage | Amazon S3, Parquet | Durable, low-cost storage for the original filings, manifests and processed data. Parquet is columnar and about 44 times smaller than the XML (97.2 GB to 2.19 GB) |
| Ingestion and parsing | Python with a streaming XML parser and PyArrow | Reads 160 MB loan files without loading them whole into memory and writes typed Parquet partitioned by trust and period |
| Compute | Python batch job in Docker on one EC2 host, with a process pool | Each trust-month is independent, so it is processed in parallel across cores. After conversion the data is a few GB, so Spark or EMR would add cost and operations without benefit |
| Orchestration | systemd timer that checks EDGAR for new filings every day, plus a manual command for backfills and reruns | Lenders file on different days of the month (CarMax and Santander around the 15th, Ally and AmeriCredit around the 26th), and corrected filings can arrive at any time. Each run downloads only new filings, so most daily runs finish quickly. Analysts do not start pipeline runs; the application shows the date the data was last updated |
| Analytics and SQL | Amazon Athena with the AWS Glue Data Catalog; DuckDB locally | Athena runs SQL directly on Parquet in S3 and is paid per query. Glue holds the table definitions. DuckDB runs the same SQL on a laptop and in tests |
| LLM provider | One model, chosen by evaluation and called through its provider’s official Python SDK; Claude Haiku 5.5 as the budgeting reference | One fixed model is simpler to secure, budget and log. The model is chosen on evaluation results, not price alone |
| Model evaluation | LiteLLM, for testing only | Runs the same test set against several candidate models through one interface, so we can compare accuracy, latency and cost before choosing. The deployed application does not use LiteLLM |
| Agent orchestration | Plain Python tool-calling loop with four typed, read-only tools: three evidence tools for claim checking and one guarded text-to-SQL tool for analyst data questions | A fixed flow with few tools is easier to limit, test and explain than a framework |
| Text-to-SQL guard | sqlglot SQL parser, read-only database role, Athena workgroup with a scan limit | Generated SQL runs only if it is a single SELECT on approved views and columns, with a row limit; the database role cannot change data |
| Validation | Pydantic | Enforces the structure of model outputs and API requests and responses |
| Vector store | Chroma, only if evaluation justifies it | The pilot starts with direct lookup of reviewed definitions. Semantic search is added only if it beats direct lookup on our test set |
| API | FastAPI | Typed REST endpoints with Pydantic and automatic OpenAPI documentation |
| Front end | React | The memo workspace needs the sentence and its evidence side by side, flags on each claim and an approval flow, which a simple dashboard tool cannot provide well |
| Document export | python-docx | Produces the reviewed Word memo with its filing references |
| Deployment | Docker Compose on EC2, Docker Hub, IAM | The same containers run locally and in the cloud. IAM limits what each service can access |
| CI/CD | GitHub Actions | Runs tests on every push and deploys after the tests pass |
| Monitoring | Amazon CloudWatch, SNS and a token and cost log | Central logs and alarms for app and pipeline failures, email notifications through SNS, and a record of model calls, tokens, cost and latency |

**Not used, and why.** Airflow, DVC and Jenkins are not needed for one scheduled batch job on one host. Spark, EMR and Kubernetes are not needed at this data size. LangGraph is not needed for a short, fixed tool flow. The pilot’s evidence tools are Python functions; an MCP server is not part of the pilot.

### 5.3 Architecture

The system has two paths. The **batch path** downloads filings, converts and checks them, and publishes measures with their evidence. The **request path** serves the three screens of the web app: **Dashboard**, **Ask the Data** and **Memo Review**. All three read the same measures and evidence, so a figure means the same thing on every screen. Routine clicks read prepared records and need no model call.

Each part of the architecture has its own diagram below.

#### Diagram 1: System architecture

```mermaid
flowchart TB
    SEC["SEC EDGAR<br/>10-D and ABS-EE filings, submissions API"]
    subgraph BATCH["Batch path: pipeline container, Docker on EC2"]
        TIMER["systemd timer or manual backfill command"] --> PIPE["Python pipeline<br/>urllib download, ElementTree parse, PyArrow write"]
    end
    subgraph AWSDATA["AWS data layer"]
        S3[("Amazon S3<br/>original filings, Parquet, evidence")]
        GLUE["AWS Glue Data Catalog<br/>table definitions"] --> ATH["Amazon Athena<br/>SQL on Parquet"]
    end
    subgraph APP["Request path: Docker Compose on EC2"]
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
    AUD -->|pass| PQ[("Amazon S3 Parquet, written with PyArrow<br/>partitioned by trust and period")]
    PQ --> FID["Conversion check against source XML<br/>record counts, sample loan IDs, dates, balances"]
    FID --> MEAS["Measures: late count, late balance, pool share<br/>Amazon Athena SQL, DuckDB locally and in tests"]
    MEAS --> CMP{"Compare with the matching report line<br/>exact decimals"}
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
    C --> G["Analyst clicks a figure"]
    G --> H["Evidence panel<br/>calculation, reported value, status, SEC filing link"]
    H --> I["Add the figure to a memo draft"]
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
    T --> U["A figure used in a memo is checked like any other claim"]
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
    F --> G["Evidence tools fetch figures, formulas, report lines<br/>prepared records in S3, Amazon Athena"]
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

#### Diagram 7: Review and approval (human in the loop)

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
| Embedding and vector pipelines | The pilot uses direct lookup of reviewed definitions. If evaluation shows that semantic search finds the right passage more often, Exhibit 103 passages are embedded once per filing version in the batch job and stored in Chroma with trust and version tags |
| LLM workflows | Diagrams 5 and 6. The agent turns plain-English questions into read-only SQL on approved views, reads memo wording and maps it to an approved measure, retrieves the lender’s definition when wording matters, asks for clarification and answers follow-up questions about a selected claim. Python and SQL do all arithmetic (5.5) |
| Guardrail and moderation layers | Between the API and the model: input checks before any model call; schema, evidence and limit checks after it. Generated SQL runs only if it is a single SELECT on approved views and columns, within row and scan limits. A citation is accepted only if trust, period, measure, unit and direction all match (5.6) |
| HITL decision points | Diagram 7. A reviewer approves or returns every memo version; any edit to a material claim cancels approval. A person approves any definition proposed from filing text before it is used. Sentences the tool cannot check are labelled for manual review, never marked verified |
| REST API endpoints | Listed below |
| Front-end application | Diagrams 4 to 7. React app with three screens: Dashboard (trends, comparisons, evidence), Ask the Data (question, SQL, result, sources) and Memo Review (claims marked by verdict, evidence beside each sentence, follow-up questions, approval and Word export). The date the data was last updated is always shown |
| Deployment and operations | Diagram 3. GitHub Actions tests the code, publishes versioned images to Docker Hub and deploys them to EC2 through an AWS IAM role. CloudWatch collects logs and raises alarms, with SNS notifications |

**REST API endpoints (FastAPI, planned)**

| Method and path | Screen | Purpose |
| --- | --- | --- |
| `GET /health` | All | Service status and the date the data was last updated |
| `GET /trusts` | All | Supported trusts and their collection periods |
| `GET /trusts/{trust_id}/measures` | Dashboard | Monthly values of each measure with its verification status |
| `GET /compare` | Dashboard | Compare a measure across trusts that use the same definition |
| `GET /evidence/{evidence_id}` | All | Calculation, inputs, reported value, report line, filing link and verification status |
| `POST /data/questions` | Ask the Data | Plain-English question; returns the validated SQL, the result, definitions and sources, or a clear limitation |
| `POST /memos` | Memo Review | Create a memo, blank or drafted from selected figures |
| `PUT /memos/{memo_id}` | Memo Review | Save a new memo version; edited claims lose their approval |
| `POST /memos/{memo_id}/versions/{version}/check` | Memo Review | Check every supported claim; returns verdicts with evidence IDs |
| `POST /memos/{memo_id}/claims/{claim_id}/questions` | Memo Review | Follow-up question about a selected claim or definition |
| `POST /memos/{memo_id}/versions/{version}/decision` | Memo Review | Reviewer approves the version or returns it for edits, with notes |
| `GET /memos/{memo_id}/versions/{version}/export` | Memo Review | Word export of an approved version with filing references |

### 5.4 Data processing and transformation

### 5.5 LLM integration strategy

### 5.6 Guardrails and fallbacks

### 5.7 Evaluation and testing

### 5.8 Proof of concept (data prototyping)

## 6. Project plan and timeline

### 6.1 Milestones

### 6.2 Timeline

## 7. Team roles and responsibilities

| Member | Project role | Primary responsibility |
| --- | --- | --- |
| Sai Lokesh Reddy Nandavarapu | Application and Cloud Integration Engineer | Analyst and reviewer application, evidence API, Word export, AWS deployment, Docker and GitHub Actions |
| Sai Gunavardhan | Data Engineer | Proof-of-concept notebook, SEC filing ingestion, XML-to-Parquet processing and source tracking |
| Dhruvi Mehta | Analytics and Validation Engineer | Metric definitions, reconciliation rules, independent validation and reviewer evaluation |
| Shravya Ushake | AI Engineer | Claim interpretation, evidence retrieval, AI evaluation and team Codelab assembly |

## 8. Risks and mitigation

### 8.1 Potential risks

### 8.2 Mitigation strategies

## 9. Expected outcomes and metrics

### 9.1 KPIs

### 9.2 Expected benefits

## 10. Token and cost report

## 11. Conclusion

Monthly auto-loan memos turn public filings into conclusions that portfolio managers and credit teams act on. The weak point is usually not the data but the wording. A single word such as “delinquency” can mean a loan count, a dollar balance or a share of the pool, and these can move in opposite directions in the same month. Today a reviewer catches this only by opening the filings and redoing the arithmetic by hand.

The CarMax Auto Owner Trust 2019-1 example shows the problem in one sentence. Between the June and July 2022 collection periods, the number of loans more than 30 days late rose by four, the balance of those loans fell by $415,179.38, and their share of the pool balance rose from 5.7598% to 5.9794% because the pool shrank faster than the late balance. Every figure in the filings is correct, yet “CarMax delinquency increased in July” is true by two measures and false by the third. A careful reviewer should not approve it as written.

Read the Loans is built for that review step. It checks each supported claim in a draft memo against the filings and returns one of four verdicts: supported, contradicted, ambiguous or insufficient evidence. For every number, the reviewer sees the calculation and the exact report lines behind it, and an unclear claim comes with suggested wording that cites its sources. Python and SQL compute every figure; the language model only reads the analyst’s sentence and matches it to a reviewed definition. Only a person can approve a claim, editing an approved claim sends it back for review, and the approved memo is exported to Word with its references. Analysts can also ask questions about the same checked data in plain English: the system turns each question into guarded, read-only SQL over approved views and shows the query, the result and the definitions it used.

By December 18 we will deliver this workflow for one trust and two months, covering the late-loan count, the late balance and the late-balance share, together with guarded text-to-SQL over the same data, deployed on AWS and tested from the data pipeline through the verdict rules, the AI layer and the API. It builds on the earlier notebook, which processed 12 trusts, 599 trust-months and 29.7 million loan-month rows; the claim-checking workflow itself is still to be built. We will measure its value directly: reviewers will check comparable memos with and without the tool, and we will report correct decisions, missed errors, false alarms, time and cost.

This project does not prove that the market needs a new product. Established vendors already offer loan data and analytics, and source-based claim checking already exists for commercial mortgage bonds. What it can show is that a focused, evidence-first review step for auto-loan memos can be built, tested and measured by a four-person team, and that every number in an approved memo leads back to the filing it came from.

## 12. References

All external links were opened on December 6, 2026.

**SEC filings for the CarMax Auto Owner Trust 2019-1 example:** [June 2022 servicer certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000038/a2019-1ex991071522.htm) · [July 2022 servicer certificate](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm) · [Exhibit 103 field explanations](https://www.sec.gov/Archives/edgar/data/1762278/000125938019000004/exhibit103january2019.xml)

**SEC rules, forms and data access:** [Regulation AB II final rule (2014)](https://www.sec.gov/rules/final/2014/33-9638.pdf) · [Form ABS-EE](https://www.sec.gov/files/formabs-ee.pdf) · [Form 10-D](https://www.sec.gov/files/form10-d.pdf) · [SEC guidance on Form ABS-EE filings](https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations/information-form-abs-ee-filings) · [EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · [SEC developer resources and fair access](https://www.sec.gov/about/developer-resources)

**Existing products and practitioner evidence:** [CreditFlow loan-level product](https://creditflowresearch.com/us-abs-loan-level-data-on-edgar) · [dv01 surveillance](https://dv01.freshdesk.com/support/solutions/articles/42000068080-dv01-portfolio-surveillance) · [LoanTape pricing](https://loantapedata.com/pricing) · [CMD+RVL Receipts](https://cmdrvl.com/tools/receipts/) · [Practitioner example of using loan tapes for analyst work](https://www.linkedin.com/posts/matt-wong-cfa_structuredfinance-dataanalytics-autoloans-activity-7361997394311352320-0eaf)

**Pricing:** AWS [EC2](https://aws.amazon.com/ec2/pricing/on-demand/) · [EBS](https://aws.amazon.com/ebs/pricing/) · [S3](https://aws.amazon.com/s3/pricing/) · [Athena](https://aws.amazon.com/athena/pricing/) · [Glue](https://aws.amazon.com/glue/pricing/) · [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) · [Claude model pricing](https://platform.claude.com/docs/en/about-claude/pricing) · [Docker Hub usage limits](https://docs.docker.com/docker-hub/usage/)

**Technical documentation:** [Parquet](https://parquet.apache.org/docs/) · [PyArrow](https://arrow.apache.org/docs/python/) · [DuckDB](https://duckdb.org/docs/) · [Amazon EC2](https://docs.aws.amazon.com/ec2/) · [Amazon S3](https://docs.aws.amazon.com/s3/) · [AWS Glue](https://docs.aws.amazon.com/glue/) · [Amazon Athena](https://docs.aws.amazon.com/athena/) · [AWS IAM](https://docs.aws.amazon.com/iam/) · [Amazon CloudWatch](https://docs.aws.amazon.com/cloudwatch/) · [systemd timers](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html) · [FastAPI](https://fastapi.tiangolo.com/) · [React](https://react.dev/) · [python-docx](https://python-docx.readthedocs.io/) · [LiteLLM](https://docs.litellm.ai/) · [Pydantic](https://docs.pydantic.dev/) · [sqlglot](https://sqlglot.com/sqlglot.html) · [Chroma](https://docs.trychroma.com/) · [Docker Compose](https://docs.docker.com/compose/) · [GitHub Actions](https://docs.github.com/en/actions) · [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) · [pytest](https://docs.pytest.org/) · [GitHub Pages](https://pages.github.com/)

**Team documents:** [Proof-of-concept notebook](notebooks/proof_of_concept.ipynb) · [Validation specification](docs/validation_spec.md) · [Notebook review, December 4](docs/notebook_review_2026_12_04.md) · [Deployment decision](docs/deployment_decision.md)
