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

- **Data engineering.** Deliver a monthly batch pipeline that downloads loan records and servicer reports from SEC EDGAR for the supported trusts. It checks reporting periods, missing fields and duplicate loan IDs, then saves the cleaned data as Parquet in S3. The pipeline calculates late-loan counts, balances and rates, compares them with the servicer’s figures where comparable, and publishes a shared dataset with each measure’s definition, calculation, filing reference and verification status.
- **Agentic analysis.** The agent uses guarded, read-only SQL to answer plain-English questions and checks memo wording against the same measures. It retrieves the lender’s filing definition when wording matters and flags claims that are unclear or compare measures with different definitions.
- **Cloud deployment.** Run the web app and Python pipeline with Docker Compose on one AWS EC2 instance. A systemd timer starts the monthly batch. Amazon S3 stores original filings, Parquet datasets and evidence. Glue Data Catalog defines the tables, and Athena queries the data in S3. GitHub Actions tests the code, publishes versioned images to Docker Hub and deploys them to EC2 using an AWS IAM role. CloudWatch collects app and pipeline logs and raises alarms for failures, with notifications through SNS.
- **User-facing application.** Deliver a React web app backed by a FastAPI API. The Dashboard lets analysts compare monthly trends across supported trusts and open the calculation and filing behind each figure. Ask the Data answers plain-English questions using guarded SQL over the same measures. Memo Review lets analysts write or draft a memo from selected figures, and reviewers can click claims to inspect their evidence, request edits, or approve the memo. Analysts can export the approved version to Word with filing references.

## 3. Project overview

### 3.1 Scope

1. **Collect.** A monthly batch will download loan-level XML, servicer reports and available field definitions from SEC EDGAR for the supported trusts. It will also load historical months on demand. Keep the original files in S3 and record the trust, reporting period and filing version, including amendments.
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

### 5.2 Technology stack

### 5.3 Architecture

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

## 12. References
