# Read the Loans

**Checking what auto-loan lenders report against the loans behind it**
DAMG 7245 · Big Data and Intelligent Analytics · Fall 2026 · Team 2

**Links:** Codelab (link pending) · [Proof-of-concept notebook](notebooks/proof_of_concept.ipynb) · Video (link pending) · [Interface mockup](mockup/read-the-loans.html) · [Workplan](workplan.md)

## Team

| Member | Responsibility | Contribution |
| --- | --- | --- |
| Sai Lokesh | Application, AWS infrastructure, Docker, CI/CD | 25% |
| Guna | Data engineering: sources, ingestion, transformation | 25% |
| Dhruvi | Reconciliation rules, analytics, numerical validation | 25% |
| Shravya | Agent, evidence retrieval, LLM evaluation | 25% |

**WE ATTEST THAT WE HAVEN'T USED ANY OTHER STUDENTS' WORK IN OUR ASSIGNMENT AND ABIDE BY THE POLICIES LISTED IN THE STUDENT HANDBOOK.**

## 1. Title

Read the Loans: Evidence-Based Reconciliation of Public Auto-Loan Disclosures

## 2. Introduction

### 2.1 Background

Lenders bundle tens of thousands of car loans into a **trust** and sell bonds backed by it to investors. Every month, each public trust files two documents on SEC EDGAR:
- a **servicer report**: the lender's own totals for the pool, such as balance owed, late payments and losses;
- a **loan file** listing every loan.

Investors mostly rely on the report, because the loan files are large XML that few people process. The filings themselves do not show whether the two agree.

### 2.2 Objective

Build a cloud-hosted application for credit analysts that answers three questions:

1. Do the lender's reported figures match the loans behind them?
2. How is the loan pool performing, using only figures that matched?
3. When a figure does not match, what evidence explains it?

## 3. Project overview

### 3.1 Scope

**In scope:**
- a fixed set of public auto-loan trusts;
- ingestion and transformation of their filings;
- per-metric reconciliation with evidence;
- delinquency trends and borrower-group analysis on reconciled data;
- one investigation and Q&A assistant;
- human review records, exports, tests, logging and cost reporting.

**Out of scope:** loss forecasting, bond valuation, investment advice, fraud detection, borrower identity tracking, and coverage of every trust in the market.

### 3.2 Users, input and output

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

For example, in Santander Drive 2019-1 at month 24, loans 61+ days late were 2.9% of the pool. By credit score at the start, it rose from 1.6% for scores of 700+ to 3.7% for scores below 550.

## 4. Problem statement

**Challenges:**
- Loan files are large XML, and every lender formats its report differently.
- Filing dates, reporting periods and amendments are easy to confuse.
- Similar labels can mean different things across lenders.
- Explanations without source evidence cannot be audited.

**Opportunity:** publish only figures that reconcile, keep the source of every number, and make mismatches easy to investigate.

## 5. Methodology

### 5.1 Data sources and volume

All data is public, from [SEC EDGAR](https://www.sec.gov/edgar), filed under Regulation AB II (since November 2016).

| Source | Contents | Use |
| --- | --- | --- |
| Form 10-D, Exhibit 99.1 | Servicer report: the lender's monthly totals | Reported figures to compare against |
| Form ABS-EE, Exhibit 102 | Loan file: one XML record per loan per month | Recompute the totals ourselves |
| Form ABS-EE, Exhibit 103 | Lender's notes on field definitions | Explain mismatches |
| EDGAR filing index | Filing dates, reporting periods, amendments | Find and align the documents |

| Scope | Volume |
| --- | --- |
| All public auto-loan trusts | 501 trusts from 27 lenders, about 4,000 GB of loan files (estimate) |
| Feasibility check: 12 trusts (Santander, AmeriCredit, Ally, CarMax) | 599 monthly loan files, 97.2 GB of XML, 29.7 million loan-month records, 2.2 GB as Parquet |

### 5.2 Technology stack

| Layer | Choice |
| --- | --- |
| Ingestion and parsing | Python, streaming XML and HTML parsers |
| Storage | Amazon S3, Parquet |
| Analytics | Amazon Athena with AWS Glue Data Catalog |
| Application and API | Streamlit, FastAPI |
| Agent | Python tool-calling loop with one LLM called through LiteLLM (the user chooses Claude, OpenAI, Gemini or another provider), Pydantic validation |
| Deployment | Docker Compose on Amazon EC2, Amazon ECR, IAM |
| CI/CD and testing | GitHub Actions (OIDC), pytest |
| Monitoring | Amazon CloudWatch, token and cost log |

### 5.3 Architecture

```mermaid
flowchart TB
    SEC[SEC EDGAR: 10-D and ABS-EE filings]
    subgraph BATCH[1. Batch job: Docker container on EC2]
        DL[Downloader<br/>manifest, SHA-256, rate limit] --> PARSE[Streaming XML and report parsers<br/>period and schema audits]
    end
    subgraph STORE[2. Storage: Amazon S3]
        RAW[(Raw filings and manifest)]
        PQ[(Parquet loan_month<br/>and definition passages)]
        REV[(Append-only review events)]
    end
    subgraph ANALYTICS[3. Analytics]
        GLUE[Glue Data Catalog<br/>table schemas] --> ATH[Amazon Athena SQL<br/>checks, eligible metrics, group rates]
    end
    subgraph APP[4. Application: Docker Compose on EC2]
        UI[Streamlit UI] --> API[FastAPI]
        API --> AGENT[Bounded investigation agent]
        AGENT --> TOOLS[Typed tools<br/>metrics, evidence, definitions]
    end
    USER((Analyst))
    LLM[One LLM provider]
    CI[GitHub Actions with OIDC<br/>tests, ECR image, deploy]
    LOG[CloudWatch logs<br/>and token/cost records]
    SEC --> DL
    DL --> RAW
    RAW --> PARSE
    PARSE --> PQ
    PQ --> GLUE
    ATH --> API
    TOOLS --> ATH
    AGENT <--> LLM
    API <--> REV
    USER --> UI
    CI -.-> BATCH
    CI -.-> APP
    APP -.-> LOG
```

**Data flow:**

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

### 5.4 Processing and reconciliation

**Ingestion:**
1. List each trust's monthly filings and number months by calendar, so a missing month shows as a gap.
2. Download the report and loan file, recording each file's source and fingerprint (SHA-256).
3. Convert each loan file into one typed Parquet table per trust per month.
4. Confirm the loan file covers the same month as the report.

**Reconciliation:**
- From the loan file we compute the pool balance at the start and end of the month, the balance 31–60, 61–90 and 91–120 days late, and the amount charged off.
- Each total is compared only with its named line in that lender's report.
- A total **reconciles** if it matches to the cent, or within $2 where the lender prints whole dollars. Otherwise it is **held**.
- A metric derived from other totals, such as the delinquency rate, is published only if all of its inputs reconcile.
- A review never changes a result. Only a corrected input or a new rule version, followed by a rerun, can.

### 5.5 LLM integration and retrieval

The LLM is used only where code cannot do the job:
- explaining a mismatch from free-text definitions;
- answering plain-language questions.

The agent calls a few typed tools (trust metrics, check evidence, field definitions, period comparison) and cannot write SQL, change data or approve results. Definitions are retrieved by trust, field and document version, with text search over the small definition corpus. Known causes such as a period mismatch are explained by code, not the LLM.

The model is called through LiteLLM, so the provider is the user's choice, not code: the user enters the model name (Claude, OpenAI, Google Gemini or another provider) and their own API key at run time, and the key is never stored. The same guardrails check every model's answer.

### 5.6 Guardrails

- Validate inputs and reject out-of-scope requests.
- Treat filing text as evidence, never as instructions.
- Every number in an answer must match the reconciled data, and every claim must cite evidence.
- Return "insufficient evidence" instead of guessing.
- If the LLM fails, the dashboard still works and the explanation is marked unavailable.

### 5.7 Evaluation and testing

| Area | Tests |
| --- | --- |
| Ingestion | Row counts, missing values, duplicates, reporting periods, reruns |
| Reconciliation | Independent test cases for each rule: pass, mismatch, wrong month, missing data |
| Application | API inputs, held metrics never shown as valid, reviews persist |
| Agent | 20+ fixed questions scored for correctness, citations and abstention |

### 5.8 Proof of concept

We tested feasibility on a laptop with 12 trusts. The loan files can be downloaded, converted and compared with each lender's report: 497 of 599 monthly comparisons matched. The proposal notebook demonstrates three real cases:

| Case | Trust and month | Result |
| --- | --- | --- |
| Match | Santander Drive 2019-1, Nov 2019 | All six totals equal the report to the cent |
| Mismatch | CarMax 2019-1, Jul 2022 | Ending balance differs by $16,705, so it is held |
| Wrong month | Ally 2019-1, Feb 2019 | The loan file covers December 2018, so it is held |

## 6. Timeline

| Dates | Milestone |
| --- | --- |
| Dec 2–4 | Proposal, notebook, Codelab and video |
| Dec 5–8 | Cloud data pipeline and reconciliation |
| Dec 9–11 | Application, API and agent integrated |
| Dec 12–14 | End-to-end testing and evaluation |
| Dec 15 | Code freeze |
| Dec 16–18 | Fixes, documentation, final submission |

## 7. Team responsibilities

- **Sai Lokesh:** Streamlit application, FastAPI, AWS setup, Docker, GitHub Actions, deployment.
- **Guna:** filing discovery, downloads, XML-to-Parquet transformation, proof-of-concept notebook.
- **Dhruvi:** reconciliation rules, Athena metrics, borrower-group analysis, numerical tests.
- **Shravya:** agent tools, retrieval, guardrails, LLM evaluation, Codelab.

Details are in [workplan.md](workplan.md).

## 8. Risks and mitigation

| Risk | Mitigation |
| --- | --- |
| Lender report formats differ | Support a fixed, tested set of lenders; mark others unavailable |
| Wrong month or definition | Period check, named-line matching, documented definitions |
| Missing data | Show it as unavailable; never fill with zero |
| LLM gives wrong answers | Typed tools, cited evidence, number checks, abstention |
| Cloud or model access fails | Early smoke test; dashboard works without the LLM |
| Costs | Limit model calls, cache results, monitor spend |

## 9. Expected outcomes and metrics

A deployed application where every published number traces back to its SEC filing. We will report:
- the share of metrics reconciled and held;
- test-case correctness;
- agent accuracy (target ≥ 90% on the fixed question set, with no unsupported numbers);
- latency and cost.

## 10. Token and cost report

Every model call logs model, input/output tokens, latency and estimated cost. Model, Athena, storage and hosting costs are reported separately. Prompts stay small: the agent receives only the evidence it retrieves, never raw loan rows.

## 11. Conclusion

Read the Loans checks lenders' monthly reports against the loans behind them, publishes only what matches, and helps analysts investigate what does not. Every number can be traced to its source filing.

## 12. References

- [SEC EDGAR developer resources and fair access](https://www.sec.gov/about/developer-resources)
- [SEC information for Form ABS-EE filings](https://www.sec.gov/rules-regulations/staff-guidance/corporation-finance-interpretations/information-form-abs-ee-filings)
- [Form ABS-EE](https://www.sec.gov/files/formabs-ee.pdf)
- [Regulation AB II final rule, 2014](https://www.sec.gov/rules/final/2014/33-9638.pdf)
- Proof-of-concept filings:
  - [Santander Drive 2019-1, Nov 2019 report](https://www.sec.gov/Archives/edgar/data/1765910/000095013119004165/d822227dex991.htm)
  - [CarMax 2019-1, Jul 2022 report](https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm)
  - [Ally 2019-1, Feb 2019 report](https://www.sec.gov/Archives/edgar/data/1763799/000176379919000019/aart2019-1_exx99xfebruaryx.htm)
- [Amazon Athena documentation](https://docs.aws.amazon.com/athena/)
- [Amazon EC2 documentation](https://docs.aws.amazon.com/ec2/)
- [GitHub Actions OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
