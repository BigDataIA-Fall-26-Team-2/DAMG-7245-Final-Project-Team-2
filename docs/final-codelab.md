summary: Checking auto-loan memo claims against SEC filings — final delivery
id: read-the-loans-final
categories: Big Data
environments: Web
status: Draft
feedback link: https://github.com/BigDataIA-Fall-26-Team-2/DAMG-7245-Final-Project-Team-2/issues
authors: Sai Lokesh, Guna, Dhruvi, Shravya

# Read the Loans: Auto-Loan Credit Analysis and Memo Review

## Overview

Duration: 2

Owner: Shravya

Links: Repository, Live app (TODO), Final video (TODO), Proposal Codelab

| Member | Responsibility | Contribution |
| :---- | :---- | :---- |
| Sai Lokesh | API, web app, AWS deployment, CI/CD | 25% |
| Guna | Data pipeline, evidence records, daily run | 25% |
| Dhruvi | Validation rules, claim set, Athena check | 25% |
| Shravya | Claim-checking agent, Ask the Data, evaluation | 25% |

WE ATTEST THAT WE HAVEN'T USED ANY OTHER STUDENTS' WORK IN OUR ASSIGNMENT AND ABIDE BY THE POLICIES LISTED IN THE STUDENT HANDBOOK.

## Problem and Users

Duration: 3

Owner: Lokesh

TODO: the problem, who uses it (analysts, reviewers, viewers), what decision it supports.

## Architecture

Duration: 5

Owner: Lokesh (everyone checks their part)

TODO: system diagram and data flow, where humans approve.

## Data Sources and Pipeline

Duration: 5

Owner: Guna

TODO: EDGAR filings, 12 trusts, 2019-01 to 2025-10, ingestion, Parquet, daily run.

## Validation and Evidence Records

Duration: 4

Owner: Dhruvi, Guna

TODO: the 3 approved measures, reconciliation statuses, the evidence record, Athena check, CarMax 2019-1 example.

## The App: Dashboard and Evidence Panel

Duration: 4

Owner: Lokesh

TODO: screens, evidence panel, memo workspace, sign-in and roles, screenshots.

## Memo Claim Checker (Agent)

Duration: 5

Owner: Shravya

TODO: rules first, then the bounded Claude Haiku agent with 3 read-only tools, Python decides the verdict, wording templates, limits, worked example.

## Ask the Data

Duration: 4

Owner: Shravya (backend), Lokesh (Ask tab)

TODO: question to guarded SQL on 3 views, what's blocked, evidence IDs, screenshot.

## Evaluation

Duration: 4

Owner: Shravya, Dhruvi

TODO: claim set, results (held-out 33/40, 0 wrong "supported", Ask the Data dev 10/10), reviewer test, caveats.

## Security and Red-Team Testing

Duration: 3

Owner: Shravya (agent and SQL attacks), Lokesh (auth and API)

TODO: attacks tried and how each was blocked, roles, secrets.

## Deployment and Operations

Duration: 3

Owner: Lokesh, Guna (daily run)

TODO: AWS, Docker, CI/CD (Continuous Integration / Continuous Deployment), SLOs (Service Level Objectives), runbook, rollback.

## Cost and Unit Economics

Duration: 3

Owner: Shravya (model cost), Lokesh (infra cost)

TODO: cost per claim and per question, infra cost, break-even.

## Run It Yourself

Duration: 5

Owner: Guna (pipeline), Lokesh (app), Shravya (evaluation)

TODO: setup and commands.

## Roadmap, Limitations and Lessons

Duration: 2

Owner: everyone, one line each

TODO: not approved yet (pool balance, newly late, 31–60 days), next steps, lessons.

## AI Use and References

Duration: 1

Owner: everyone

TODO: link each person's AI log, references.
