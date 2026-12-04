# Read the Loans: Validation Specification

**Owner:** Dhruvi · **Reviewer:** Guna (P6), Shravya (P7) · **Rule version:** `rules-v1` · **Status:** proposal design, December 3, 2026

This document defines how each check works: what we calculate from the loan file, what we compare it with, when a figure is reconciled, held or unavailable, and the results we expect. It is a design for the final system. The proof-of-concept notebook (`notebooks/proof_of_concept.ipynb`, rule version `poc-v1`) already follows most of it. Section 8 lists where the notebook and this spec still differ.

---

## 1. Statuses

Every check record gets exactly one status.

| Status | Meaning | Shown to the analyst as |
| --- | --- | --- |
| `reconciled` | Our total equals the lender's named report line within the tolerance in §4 | A valid figure, usable in trends, groups and agent answers |
| `held` | A rule exists for this check, but the check failed or could not run safely | Our value, the reported value, the difference and the reason. Never used in analysis |
| `unavailable` | No rule can run by design: the lender or metric is not supported, the data field does not exist, or the filing is missing | "Not available" with the reason. Never shown as zero |

**The difference between held and unavailable:** *held* means "something went wrong and needs investigating"; *unavailable* means "we never had a way to check this." A held figure shows up in the investigation queue. An unavailable one does not.

### Reason codes

| Code | Status | When |
| --- | --- | --- |
| `EXACT` | reconciled | Equal to the cent |
| `ROUNDED` | reconciled | Report prints whole dollars and the difference is within $2 (§4) |
| `VALUE_MISMATCH` | held | Both values exist and differ beyond tolerance |
| `LINE_NOT_FOUND` | held | A named line is defined for this lender, but it is not in this month's report |
| `PERIOD_MISMATCH` | held | The loan file's reporting period is not the 10-D month |
| `AUDIT_FAILED` | held | Empty loan file, duplicate loan IDs, or no reporting period in the file |
| `INPUT_INCOMPLETE` | held | A loan that should count has a missing value in a field the metric needs |
| `INPUTS_NOT_RECONCILED` | held | A derived metric has at least one input that is held |
| `NOT_SUPPORTED` | unavailable | No named report line is defined for this lender and metric |
| `FIELD_ABSENT` | unavailable | The field the metric needs is missing for every loan in the file |
| `FILING_MISSING` | unavailable | The month is a calendar gap: no 10-D or no loan file was filed |

---

## 2. The six base metrics

All sums are calculated as decimals to the cent (`decimal(18,2)`), never as floating-point numbers. Field names are the SEC ABS-EE Exhibit 102 auto-loan fields.

| Metric | Definition | Which loans count | Loan-file field(s) | Unit |
| --- | --- | --- | --- | --- |
| `begin_balance` | Pool balance at the start of the month | Every loan record in the file | `reportingPeriodBeginningLoanBalanceAmount` | USD |
| `end_balance` | Pool balance at the end of the month | Every loan record in the file (paid-off loans add $0) | `reportingPeriodActualEndBalanceAmount` | USD |
| `dq31_60` | Ending balance of loans 31–60 days late | Ending balance > 0 and days late between 31 and 60, inclusive | `reportingPeriodActualEndBalanceAmount`, `currentDelinquencyStatus` | USD |
| `dq61_90` | Ending balance of loans 61–90 days late | Ending balance > 0 and days late 61–90, inclusive | same | USD |
| `dq91_120` | Ending balance of loans 91–120 days late | Ending balance > 0 and days late 91–120, inclusive | same | USD |
| `charged_off` | Principal charged off this month | Every loan record in the file | `chargedoffPrincipalAmount` | USD |

**Notes on the definitions**
- `currentDelinquencyStatus` is read as the number of days past due. Loans more than 120 days late are not in any bucket, because the lenders' report lines stop at 120.
- A bucket with no loans in it is a real $0.00. A field that is missing is never treated as $0.00 (see §5).
- `charged_off` is compared with each lender's **Defaulted Receivables** line. "Charged off" and "defaulted" may not mean the same thing for every lender. That is the leading explanation for the CarMax mismatch (§7).

---

## 3. Named report lines per lender

Each total is compared **only** with its named line in that lender's servicer report (Form 10-D, Exhibit 99.1), never with any equal number found elsewhere on the page.

| Metric | Santander Drive | CarMax |
| --- | --- | --- |
| `end_balance` | End of period aggregate Principal Balance | Pool Balance on the close of the last day of the related Collection Period |
| `begin_balance` | Beginning of period aggregate Principal Balance | Pool Balance on the close of the last day of the preceding Collection Period |
| `dq31_60` | Delinquent 31-60 days (dollar column) | 31 to 60 days past due (dollar column) |
| `dq61_90` | 61-90 days (dollar column) | 61 to 90 days past due (dollar column) |
| `dq91_120` | 91-120 days (dollar column) | 91 to 120 days past due (dollar column) |
| `charged_off` | Defaulted Receivables | Defaulted Receivables (numbered item) |

AmeriCredit and Ally lines are added once Guna freezes the support matrix (P5). Until a lender's lines are written and tested, its checks are `unavailable / NOT_SUPPORTED`. For Ally 2019-1, February 2019, the wrong-month rule (§5.1) applies before any line lookup, so that case is unaffected.

**Reading the printed number**
- Commas and the dollar sign are removed.
- A dash (–, —, -) printed in the amount position means $0.00.
- A number in parentheses, such as `(1,234.56)`, is **negative**.
- Whether the printed number has cents decides which tolerance applies (§4).

---

## 4. Tolerance

`difference = computed_value − reported_value`, so a positive difference means our sum from the loans is higher than the report.

| Outcome | Rule | Status / code |
| --- | --- | --- |
| Exact | Difference is $0.00 when both values are compared as decimals to the cent | `reconciled / EXACT` |
| Rounded | The report prints the line **without cents**, the reported amount is at least $1,000, and the absolute difference is at most $2.00 | `reconciled / ROUNDED` |
| Anything else | Any other difference, however small | `held / VALUE_MISMATCH` |

**Why these numbers**
- **To the cent:** both sides come from the same lender's books, so a correct total should match exactly. Any gap means a different definition or different data, which is what the analyst needs to know.
- **$2 for whole-dollar reports:** rounding one total can move it by up to $0.50. A few lenders build the total from rounded sub-lines, which can add a little more. $2 covers that and nothing else.
- **At least $1,000:** on a small amount, $2 could be a large share of the value. Below $1,000 the check must be exact.

---

## 5. Hold rules

The rules are applied in this order. The first rule that applies decides the status.

### 5.1 Month-level gates: hold all six metrics

| Condition | All six metrics |
| --- | --- |
| No 10-D or no loan file for the calendar month | `unavailable / FILING_MISSING` |
| Loan file's `reportingPeriodEndingDate` is not the 10-D month, or the file states several periods | `held / PERIOD_MISMATCH` |
| Loan file has zero loans, or no reporting period at all | `held / AUDIT_FAILED` |
| Any `assetNumber` appears more than once | `held / AUDIT_FAILED` |

When a gate fails, no totals are calculated and **six records** are written, one per metric, each with the same reason. That keeps the counts per metric consistent for the UI and the KPIs.

### 5.2 Metric-level rules: each metric stands on its own

| Condition | Affected metric(s) | Status / code |
| --- | --- | --- |
| No named line defined for this lender and metric | That metric | `unavailable / NOT_SUPPORTED` |
| The needed field is missing for **every** loan in the file | That metric | `unavailable / FIELD_ABSENT` |
| `end_balance` is missing for **some** loans | `end_balance` and all three delinquency buckets (they sum the ending balance) | `held / INPUT_INCOMPLETE` |
| `begin_balance` or `charged_off` is missing for some loans | That metric | `held / INPUT_INCOMPLETE` |
| A loan with ending balance > 0 has a missing `currentDelinquencyStatus` | All three delinquency buckets (the loan cannot be placed in any of them) | `held / INPUT_INCOMPLETE` |
| Named line defined but not found in this month's report | That metric | `held / LINE_NOT_FOUND` |
| Otherwise | That metric | Tolerance rule (§4) |

**One mismatch does not spread.** A charge-off mismatch does not hold a matching balance, and a balance mismatch does not hold a matching delinquency bucket. Each metric is checked against its own line.

### 5.3 Derived metrics

A derived metric is published only if **every** input is `reconciled`.

| Derived metric | Formula | Inputs |
| --- | --- | --- |
| 61–120 day delinquency rate | (`dq61_90` + `dq91_120`) ÷ `end_balance` | `dq61_90`, `dq91_120`, `end_balance` |
| 31–120 day delinquency rate | (`dq31_60` + `dq61_90` + `dq91_120`) ÷ `end_balance` | all three buckets, `end_balance` |
| Delinquency by borrower group | Same rate, within a group (for example a credit-score band) | Same pool-level inputs as the rate |

- Any input `held` → the derived metric is `held / INPUTS_NOT_RECONCILED`, and the record lists which inputs.
- Any input `unavailable` (and none held) → the derived metric is `unavailable`.
- Group results always carry their denominator: the number of loans and the balance in each group, including a "no score" group for loans whose credit score is missing or a text code. Groups are never silently dropped.

### 5.4 Reviews

An analyst review is an append-only note. It never changes a status. A held figure becomes reconciled only through a corrected input or a new rule version (`rules-v2`, …), followed by a rerun. Old records keep their rule version, so results can always be traced.

---

## 6. Expected results

### 6.1 Three real cases (from the proof-of-concept run `20261203T225418Z`)

| Case | Metric | Our value | Reported | Difference | Expected status |
| --- | --- | --- | --- | --- | --- |
| Santander Drive 2019-1, Nov 2019 | `end_balance` | 798,830,555.43 | 798,830,555.43 | 0.00 | reconciled / EXACT |
| | `begin_balance` | 831,288,970.85 | 831,288,970.85 | 0.00 | reconciled / EXACT |
| | `dq31_60` | 52,834,509.16 | 52,834,509.16 | 0.00 | reconciled / EXACT |
| | `dq61_90` | 19,073,476.17 | 19,073,476.17 | 0.00 | reconciled / EXACT |
| | `dq91_120` | 8,574,092.65 | 8,574,092.65 | 0.00 | reconciled / EXACT |
| | `charged_off` | 8,696,234.92 | 8,696,234.92 | 0.00 | reconciled / EXACT |
| | 61–120 day rate | 3.46% | | | published |
| CarMax 2019-1, Jul 2022 | `end_balance` | 234,466,608.75 | 234,449,903.54 | +16,705.21 | held / VALUE_MISMATCH |
| | `begin_balance` | 250,598,893.93 | 250,598,410.03 | +483.90 | held / VALUE_MISMATCH |
| | `dq31_60` | 8,500,588.72 | 8,500,588.72 | 0.00 | reconciled / EXACT |
| | `dq61_90` | 4,497,311.55 | 4,497,311.55 | 0.00 | reconciled / EXACT |
| | `dq91_120` | 1,020,870.61 | 1,020,870.61 | 0.00 | reconciled / EXACT |
| | `charged_off` | 781,036.60 | 579,276.90 | +201,759.70 | held / VALUE_MISMATCH |
| | 61–120 day rate | | | | held / INPUTS_NOT_RECONCILED (`end_balance`) |
| Ally 2019-1, Feb 2019 | all six | not calculated | not read | | held / PERIOD_MISMATCH (loan file period 12-31-2018) |

**Totals:** Santander 6 reconciled, 0 held. CarMax 3 reconciled, 3 held. Ally 0 reconciled, 6 held.

The Santander breakdown by credit-score band (61–120 days late, share of balance) runs from 1.63% for 700+ to 5.23% for scores below 550, with 5.67% in the "no score" group.

### 6.2 Synthetic edge cases

Each case is a small hand-made loan file and report (`is_synthetic: true`), built so the right answer is known before the code runs. Each one tests a single rule.

| ID | Case | Set-up | Expected result |
| --- | --- | --- | --- |
| S1 | Missing value | One loan's ending balance is null | `end_balance` and the three buckets held / INPUT_INCOMPLETE; `begin_balance`, `charged_off` checked normally |
| S2 | Duplicate loan ID | The same `assetNumber` appears twice | All six held / AUDIT_FAILED; no totals calculated |
| S3 | Report line not found | The report omits the "61 to 90 days" line | `dq61_90` held / LINE_NOT_FOUND; the other five checked normally |
| S4 | Days-late missing on an owing loan | Ending balance > 0, `currentDelinquencyStatus` null | All three buckets held / INPUT_INCOMPLETE; both balances and `charged_off` checked normally; delinquency rate held |
| S5 | Days-late missing on a paid-off loan | Ending balance 0, status null | No effect; the loan cannot be in any bucket |
| S6 | Bucket edges | Loans at 30, 31, 60, 61, 90, 91, 120, 121 days | 31 and 60 in `dq31_60`; 61 and 90 in `dq61_90`; 91 and 120 in `dq91_120`; 30 and 121 in none |
| S7 | Rounded report, within tolerance | Ours 1,234,567.40, printed `1,234,568` | reconciled / ROUNDED |
| S8 | Rounded report, just outside | Ours 1,234,565.99, printed `1,234,568` (difference 2.01) | held / VALUE_MISMATCH |
| S9 | Rounded but small amount | Ours 998.60, printed `999` | held / VALUE_MISMATCH (below $1,000 needs exact) |
| S10 | Printed with cents, off by one cent | Ours 500,000.01, printed `500,000.00` | held / VALUE_MISMATCH |
| S11 | Dash means zero | Printed `–`; ours 0.00 / ours 12.00 | reconciled / EXACT; held / VALUE_MISMATCH |
| S12 | Negative in parentheses | Printed `(1,250.00)`, ours −1,250.00 | reconciled / EXACT (not read as +1,250.00) |
| S13 | Field absent | No `chargedoffPrincipalAmount` in any loan | `charged_off` unavailable / FIELD_ABSENT, not $0.00 |
| S14 | Lender not supported | A lender with no named lines | All six unavailable / NOT_SUPPORTED |
| S15 | Wrong month | File period 12-31-2018, 10-D month 2019-02 | All six held / PERIOD_MISMATCH (mirrors the real Ally case) |
| S16 | Empty file / no period | Zero loans; or loans with no period field | All six held / AUDIT_FAILED |
| S17 | Charge-off mismatch only | Balances and buckets match; charge-off off by $10 | Only `charged_off` held; the other five reconciled; rate published |
| S18 | Review does not release | Analyst records "looks fine" on a held figure | Status stays held |

**Pass condition:** every case produces exactly the expected status and reason code for every metric. Target 18 of 18.

### 6.3 How the checks are built and tested

The six totals and the hold rules are written as SQL that runs unchanged in DuckDB (on a laptop and in pytest, in seconds, without AWS) and in the cloud query engine the team chooses at the first smoke test (Athena or DuckDB on EC2). Money is parsed with Python `Decimal`, not `float`.

---

## 7. Open investigation: CarMax balances and charge-offs

CarMax is the main source of held months in the feasibility run. CarMax's field definitions (Exhibit 103, Item 3(f)(15), "Other Principal Adjustment") link pool balances to charged-off principal.

**Evidence from the feasibility run** (147 CarMax months):
- The beginning and ending balances each differ from the report in 82 of 147 months, which supports the balance hypothesis below.
- For charge-offs, the report line was **not found** in 81 of 147 months, with 65 exact matches and 0 close. Most charge-off holds are a line-lookup failure, not a value difference.

**First step:** fix the charge-off report-line lookup for CarMax, then rerun. Only the months that are still held after that go into the tests below.

**Hypothesis:** the lender removes charged-off loans from its pool balance differently from how the loan file reports them, and its "Defaulted Receivables" line is not the same quantity as the sum of `chargedoffPrincipalAmount`.

**Test design (rules-v2 candidate):**
1. For each held CarMax month, compute the ending balance of loans with `chargedoffPrincipalAmount > 0` this month, and of loans in the bucket above 120 days.
2. Check whether either amount equals the `end_balance` difference to the cent.
3. Do the same for `begin_balance` using the previous month's charged-off loans.
4. Compare `charged_off` with alternatives: charged-off principal net of recoveries (`recoveredAmount`, `repossessedProceedsAmount`) and the balance of newly defaulted loans.

**Decision rule:** if one definition explains **every** held CarMax month exactly, it becomes a documented CarMax-specific definition in `rules-v2`, and those months are rerun. If it explains only some months, the months stay held, and the finding is recorded as evidence the agent can cite.

---

## 8. Notebook vs. spec: differences to fix in the final build

These were found while checking the notebook's outputs against this spec. None of them changes the three real results above.

| # | Notebook (`poc-v1`) | Spec (`rules-v1`) | Effect if not fixed |
| --- | --- | --- | --- |
| 1 | Missing sums become 0 (`coalesce(..., 0)`, `float(v or 0)`) | Missing field → unavailable; missing values → held (§5.2) | A file without charge-off data would look like a $0 charge-off month |
| 2 | Parentheses are stripped, so `(1,234)` reads as +1,234 | Parentheses = negative (§3) | A negative adjustment could match a positive total by accident |
| 3 | Totals compared as `float` | Compared as decimals to the cent | Tiny floating-point errors near the tolerance edge |
| 4 | "Owing, days-late missing" is counted in the audit but does not hold anything | Holds the three buckets (§5.2) | A loan with no days-late value silently drops out of every bucket |
| 5 | Wrong-month case exports one record with `metric_name: "all"` | Six records, one per metric (§5.1) | UI and KPI counts per metric would be off |
| 6 | The $1,000 minimum for the rounded rule is checked on **our computed** value | Checked on the **reported** amount (§4) | Near $1,000 the two can disagree; the final build follows the spec |

---

## 9. KPIs (P7)

Every KPI has a stated numerator and denominator, and is reported per lender as well as overall. We report only what we measure. No time-saved or value claims are made without measurement.

### 9.1 Data and reconciliation

| KPI | Numerator | Denominator | Prototype / target |
| --- | --- | --- | --- |
| Month reconciliation rate | Trust-months with all six metrics reconciled | Trust-months checked (excluding `FILING_MISSING`) | Prototype (looser rule): 497 of 599; not comparable, re-measured under `rules-v1` |
| Metric pass rate (per metric) | Checks for metric *m* reconciled | Checks for *m* that were held or reconciled | Reported, no target |
| Hold reason mix | Held checks with reason *r* | All held checks | Reported |
| Coverage | Trust-months with a check record | Trust-months in the frozen support matrix | 100% |
| Unavailable rate | Unavailable checks | All checks | Reported |
| Rule test pass rate | Synthetic cases with every expected status and code | Synthetic cases (§6.2) | 18 of 18 |
| Real-case regression | Real-case checks matching §6.1 | 18 real checks (3 cases × 6) | 18 of 18 |
| Group coverage | Balance in groups with a known value | Total balance in the breakdown | Reported with every group result |

**About the prototype figure.** The feasibility run (`final-project/reports/RESULTS.md`) used a looser rule than `rules-v1`: a month passed if the reporting period matched, both pool balances matched, and at least 2 of the other 4 dollar totals matched. For Ally, the ending balance matched only under a second, labeled definition in 122 months. So 497 of 599 does **not** mean all six metrics reconciled, and it cannot be compared directly with the `rules-v1` rate.

### 9.2 Application and agent

| KPI | Numerator | Denominator | Target |
| --- | --- | --- | --- |
| Leak rate | Held or unavailable values shown as valid in the UI, exports or agent answers | All values shown | 0 |
| Agent answer status | Answers with the expected status (`answered`, `insufficient_evidence`, `refused`, `unavailable`) | Questions in the frozen 20-case set | ≥ 90% (same as README §5.7) |
| Agent grounding failures | Answers with any number or evidence ID not found in that answer's tool results | Questions in the frozen 20-case set | 0 |
| Abstention accuracy | `insufficient_evidence` or `refused` given when expected | Questions in the set that should get one of these | 100% |
| Cost per answer | Total model cost (USD) | Agent answers | Reported, with the model name |
| Latency | p50 and p95 seconds per answer | Agent answers | Reported |

---

## 10. Change log

| Date | Change | Reason |
| --- | --- | --- |
| Dec 3, 2026 | `rules-v1` written | P6/P7 proposal deliverable |
| Dec 3, 2026 | Prototype 497 of 599 labeled as a looser rule; CarMax feasibility evidence and line-lookup first step added (§7); difference #6 added (§8) | Guna's review of the P6 PR |
