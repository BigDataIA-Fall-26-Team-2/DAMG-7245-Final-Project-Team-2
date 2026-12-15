# Read the Loans: Validation Specification

**Owner:** Dhruvi · **Reviewer:** Guna (P6), Shravya (P7) · **Rule version:** `rules-v2` · **Status:** rules-v2, December 11, 2026 (late-loan rule, lender evidence and the shared evidence record; see §10)

This document defines how each check works: what we calculate from the loan file, what we compare it with, when a figure is reconciled, not reconciled, held or without comparable evidence, and the results we expect. The proof-of-concept notebook (`notebooks/proof_of_concept.ipynb`, rule version `poc-v1`) already follows most of it. Section 8 lists where the notebook and this spec still differ.

Every check is saved as one record in the shared format in `contracts/evidence.py` (`evidence-record-v1`), which the pipeline, the validation code, the API and the agent all import. `rules_version` on each record names the rules that produced it; `schema_version` names the record layout.

---

## 1. Statuses

Every check record gets exactly one status. Only `reconciled` is verified evidence (`EvidenceRecord.is_verified`).

| Status | Meaning | Shown to the analyst as |
| --- | --- | --- |
| `reconciled` | Our total equals the lender's named report line within the tolerance in §4 | A valid figure, usable in trends, groups and agent answers |
| `not_reconciled` | Both values exist and differ beyond the tolerance | Our value, the reported value and the difference. Never used in analysis |
| `held` | A rule exists for this check, but the check failed, could not run safely, or the rule is not settled for this lender | Our value (if any, marked provisional), the reported value, the difference and the reason. Never used in analysis, **even when a provisional value equals the report** |
| `no_comparable_evidence` | No filing, no named line in the report, or the line measures something else (was `unavailable` in rules-v1) | "Not available" with the reason. Never shown as zero |
| `reported` | The filing's own number, not recomputed from the loan file | Shown as "reported by the servicer, not checked" |

**The difference between held and no_comparable_evidence:** *held* means "something went wrong or is undecided and needs investigating"; *no_comparable_evidence* means "there is nothing to check this against." A held figure shows up in the investigation queue.

**Difference:** `difference = computed_value − reported_value` (§4). It is null when either value is missing, and when the status is `no_comparable_evidence` (the two numbers measure different things, so a difference would mislead).

### Reason codes

Each code belongs to one status; `contracts/evidence.py` refuses a record whose code does not match its status.

| Code | Status | When |
| --- | --- | --- |
| `EXACT` | reconciled | Equal to the cent (counts: equal) |
| `ROUNDED` | reconciled | Report prints whole dollars and the difference is within $2 (§4); a percent within the rounding of its printed digits |
| `VALUE_MISMATCH` | not_reconciled | Both values exist and differ beyond tolerance |
| `PERIOD_MISMATCH` | held | The loan file's reporting period is not the 10-D month |
| `AUDIT_FAILED` | held | Empty loan file, duplicate loan IDs, or no reporting period in the file |
| `INPUT_INCOMPLETE` | held | A loan that should count has a missing value in a field the metric needs |
| `INPUTS_NOT_RECONCILED` | held | A derived metric has at least one input that is held |
| `DEFINITION_UNRESOLVED` | held | The inputs are present, but which loans the lender's report counts is not settled for this case (§2.3) |
| `LINE_NOT_FOUND` | no_comparable_evidence | A named line is defined for this lender, but it is not in this month's report |
| `NOT_COMPARABLE` | no_comparable_evidence | The report's line measures something else (for example a share of the beginning-of-month balance), or its base is $0, or the report says the seller bought back the remaining loans (a buy-back line above $0 and an end balance of $0) while the loan file still shows a pool above $0 (§2.3) |
| `NOT_SUPPORTED` | no_comparable_evidence | No named report line is defined for this lender and metric |
| `FIELD_ABSENT` | no_comparable_evidence | The field the metric needs is missing for every loan in the file |
| `FILING_MISSING` | no_comparable_evidence | The month is a calendar gap: no 10-D or no loan file was filed |
| `REPORTED_ONLY` | reported | The number is taken from the report and not recomputed |

---

## 2. Metrics

All sums are calculated as decimals to the cent (`decimal(18,2)`), never as floating-point numbers. Field names are the SEC ABS-EE Exhibit 102 auto-loan fields.

### 2.1 The six base metrics (the six-number check, `pipeline/reconcile.py`)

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
- The three buckets above still use "ending balance > 0" (rules-v1). Moving them to the late-loan rule in §2.2 is open (§2.4).

### 2.2 The three late-loan measures (the evidence record, `pipeline/evidence.py`)

These are the numbers the memo claims are checked against. Each is computed for every trust-month and compared with the lender's named report line (§3).

| Measure | Definition | Unit | Report base |
| --- | --- | --- | --- |
| `late_count` | Loans **in the pool** more than 30 days past due at the end of the collection period | loans | — |
| `late_balance` | Principal still owed at the end of the period by the loans in `late_count` | USD | — |
| `late_share` | `late_balance` as a percent of the **end-of-period pool balance printed in the servicer report** | percent | the report's own pool line, not the loan file's sum |

**Which loans are late (rules-v2):** `currentDelinquencyStatus > 30` (31 days or more) **and** no `zeroBalanceCode`.
- *In the pool* means the loan has no zero-balance code: it was not paid off, charged off or bought back.
- **Any balance counts.** A late loan in the pool that owes $0 is counted and adds $0; one that owes less than $0 (a credit) is counted and adds its negative amount. A $0 balance alone does not mean the loan left the pool.
- A late loan **with** a zero-balance code has left the pool and is not counted, whatever its balance.
- Missing values are never read as 0 or as "current": see §5.2.

**Example (PR #32 review):** three loans, each 45 days late. A owes $500 with no zero-balance code; B owes $0 with no code; C owes $0 and has a code. `late_count = 2` (A and B), `late_balance = $500`. C has left the pool.

### 2.3 Which loans count as late, by lender: evidence and confidence

A report match supports a rule but does not prove it. The basis for each lender is recorded, and the lender whose reports fit no single rule is held (CarMax, below).

| Lender | Filing text on the zero-balance code (Ex. 103) | Late loan-months at $0 / below $0 (599 months) | Late count matches the report: rules-v2 / "balance > 0" | Confidence | Rule |
| --- | --- | --- | --- | --- | --- |
| Santander Drive | Item 3(f)(24)(i): "This item will be omitted for a receivable if such receivable is an active loan on the last day of the reporting period." | 319 / 0 | 160 of 160 / 42 of 160 | High: filing text, and every month fits | rules-v2 |
| AmeriCredit | Status items are "omitted if the receivable is not in the particular status during the reporting period", which "applies to items 3(f)(24)(i) Zero balance Effective date, 3(f)(24)(ii) Zero balance code" | 0 / 0 | 156 of 159 / 156 of 159 | High for the field meaning; no month has a late loan at or below $0, so the choice changes nothing | rules-v2 |
| Ally | Not defined | 2 / 7 (−$32.08, in 3 months, all July 2020) | 128 of 128 / 123 of 128 | Medium: no filing text, but the reports fit this rule every month, including the 3 months with loans below $0 (all 3 numbers match only when they are counted) | rules-v2 |
| CarMax | Not defined | 0 / 24 (−$118,200.61, in 23 months) | 56 of 147 / 56 of 147 | Low for loans below $0: in the 23 months, the report's late balance fits counting them in 11, leaving them out in 5, and neither in 7 | rules-v2, with the exception below |

**CarMax exception (provisional, until settled):** in a CarMax month where a **late** loan in the pool owes less than $0, all three measures are `held / DEFINITION_UNRESOLVED`.
- The record keeps the provisional value under rules-v2 (counting those loans), the report value and the difference, for audit.
- It also keeps two labelled diagnostics: the value counting them and the value leaving them out, each with its difference from the report. **Neither is an approved answer**, even when one of them matches the report. The rule is never chosen month by month from whichever value matches.
- Negative balances are kept as they are: never set to $0.
- A CarMax loan below $0 that is **not** late does not hold the three measures: `late_share` divides by the report's own pool balance, so the loan file's negative balances do not change it. It does hold the diagnostic `pool_check` (the loan file's pool sum against the report's pool line), whose meaning depends on the same unsettled treatment.
- Example (PR #32 review): A owes $500 and B owes −$20, both 45 days late, report pool $1,000. Counting B: 2 loans, $480, 48%. Leaving B out: 1 loan, $500, 50%. All three are held, even if the report prints $480.
- Effect on the 599 months: 23 CarMax months are held for this reason (19 of them failed and 4 passed under the provisional rule).
- To settle it: find CarMax filing text or other issuer/servicer evidence on how its report treats loans below $0, record the decision and a new rule version here, then rerun those months.

**What the lenders' own documents say (`pipeline/lender_notes.py`).** A rule may depend on a lender's or trust's own words only through two tables in `data/reference/`, each row with the exact words and the filing they come from:

- `lender_field_notes.csv`: the lender's field notes (Ex. 103, filed with every loan file). AmeriCredit, item 3(f)(25): "This data item is populated in all instances unless the vehicle has been (i) repossessed, (ii) paid in full or (iii) is a Liquidated Receivable". So an AmeriCredit loan in the pool with an empty days-late field **and** marked repossessed is known, not missing: it is not counted as late and does not hold the month (§5.2); the reason says how many such loans there were. Its prospectus also leaves repossessed loans out of its delinquency table. The other three lenders' notes do not say what an empty field means, so it still holds their month.
- `trust_late_rules.csv`: each trust's prospectus (424B5) on **when a payment counts as missed**. All four lenders count days late from the contract's due date, and every report's buckets start at 31 days, so "more than 30 days" fits all four. But a short payment makes a loan late under different rules:

| Lender | When a payment counts as missed (prospectus) |
| --- | --- |
| CarMax | A scheduled payment not made by its due date; a partial payment counts when it is more than $50 short. CarMax 2020-4 adds that the servicer may change the $50 later |
| AmeriCredit | Less than 90% of a scheduled payment made by its due date |
| Santander Drive | "The required portion" of a scheduled payment not paid by its due date; the amount is not stated |
| Ally | Not stated in the prospectus |

  So within one lender our numbers mean what its report means; across lenders "late" is not exactly the same thing. Every evidence record's `definition` names its own trust's rule and prospectus, or says the prospectus has not been read yet (a new trust).

**A pool the seller bought back.** When a report prints a line saying the seller bought back the pool (a buy-back or clean-up call line with an amount above $0) and an end-of-period pool balance of $0, while the loan file still shows a pool above $0, the two describe the pool at different moments. A measure whose numbers differ is then `no_comparable_evidence / NOT_COMPARABLE`, not `not_reconciled`; both values are kept, the reason quotes the report's buy-back line, and a loan with an empty days-late field is still named in the reason. A $0 pool alone is not enough: without the buy-back line (or with a line of $0), a mismatch stays `not_reconciled` and a hold stays `held` (§5.2), because a $0 pool by itself does not show that the files describe different moments. Example: AmeriCredit 2019-1, August 2023, line 6 "Seller's Exercise of 10% Option" $127,981,001 and line 9 end balance $0 (the seller bought back every remaining loan once the pool fell below 10% of its first size). This applies to the last month of AmeriCredit 2019-1, 2019-3 and 2020-3. If the numbers still match (both $0), the month is reconciled as usual.

### 2.4 Open items for rules-v2

- The six-number check's buckets (§2.1) still use "ending balance > 0". The late-loan rule in §2.2 should replace it there too, so there is one rule for "late"; until then the bucket names (`dq31_60` …) and the late measures (`late_count` …) stay separate.
- The CarMax exception in §2.3.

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

**Late-loan measures (§2.2), all four lenders.** Line numbers are as printed in the 2019-1 trusts' reports; the code reads each report's own number into `report_line`.

| Measure | CarMax | Santander Drive | AmeriCredit | Ally |
| --- | --- | --- | --- | --- |
| `late_count`, `late_balance` | 74e "Total Past Due (sum a - d)" | {85} "Total" row of the delinquency table | {121} "Total" row of the delinquency table | Sum of the 4 rows "31 - 60 days", "61 - 90 days", "91 - 120 days", "> 120 days" (Ally prints no total) |
| `late_share` | 74f "Delinquent Loans as a percentage of end of period Pool Balance" | {85} "Total" row, percent column | {121} "Total" row, percent column: a share of the **beginning**-of-month balance, so `no_comparable_evidence / NOT_COMPARABLE` | Sum of the 4 percent columns |
| Pool balance the share divides by | 5 "Pool Balance on the close of the last day of the related Collection Period" | {8} "End of period aggregate Principal Balance" | {8} "End of period Aggregate Principal Balance" | "Aggregate Receivables Principal Balance", Ending column |

**Six base metrics:** AmeriCredit and Ally lines are added once Guna freezes the support matrix (P5). Until a lender's lines are written and tested, its checks are `no_comparable_evidence / NOT_SUPPORTED`. For Ally 2019-1, February 2019, the wrong-month rule (§5.1) applies before any line lookup, so that case is unaffected.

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
| Anything else | Any other difference, however small | `not_reconciled / VALUE_MISMATCH` |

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
| No 10-D or no loan file for the calendar month | `no_comparable_evidence / FILING_MISSING` |
| Loan file's `reportingPeriodEndingDate` is not the 10-D month, or the file states several periods | `held / PERIOD_MISMATCH` |
| Loan file has zero loans, or no reporting period at all | `held / AUDIT_FAILED` |
| Any `assetNumber` appears more than once | `held / AUDIT_FAILED` |

When a gate fails, no totals are calculated and **six records** are written, one per metric, each with the same reason. That keeps the counts per metric consistent for the UI and the KPIs.

### 5.2 Metric-level rules: each metric stands on its own

| Condition | Affected metric(s) | Status / code |
| --- | --- | --- |
| No named line defined for this lender and metric | That metric | `no_comparable_evidence / NOT_SUPPORTED` |
| The needed field is missing for **every** loan in the file | That metric | `no_comparable_evidence / FIELD_ABSENT` |
| `end_balance` is missing for **some** loans | `end_balance` and all three delinquency buckets (they sum the ending balance) | `held / INPUT_INCOMPLETE` |
| `begin_balance` or `charged_off` is missing for some loans | That metric | `held / INPUT_INCOMPLETE` |
| A loan **in the pool** (no `zeroBalanceCode`), whatever its balance, has a missing `currentDelinquencyStatus` (rules-v2; was "ending balance > 0"), unless the lender's notes say what the empty field means (AmeriCredit: the car was repossessed, and the loan is marked repossessed; §2.3) | All three delinquency buckets and `late_count`, `late_balance` (the loan cannot be placed); `late_share` as a derived metric | `held / INPUT_INCOMPLETE`; `late_share`: `held / INPUTS_NOT_RECONCILED` |
| A loan in the pool has a missing ending balance | `late_count`, `late_balance`; `late_share` as a derived metric | same as above |
| CarMax: a late loan in the pool owes less than $0 (§2.3) | `late_count`, `late_balance`, `late_share` | `held / DEFINITION_UNRESOLVED`, provisional value and both readings kept |
| Named line defined but not found in this month's report | That metric | `no_comparable_evidence / LINE_NOT_FOUND` |
| Otherwise | That metric | Tolerance rule (§4) |

**One mismatch does not spread.** A charge-off mismatch does not hold a matching balance, and a balance mismatch does not hold a matching delinquency bucket. Each metric is checked against its own line.

### 5.3 Derived metrics

A derived metric is published only if **every** input is `reconciled`.

| Derived metric | Formula | Inputs |
| --- | --- | --- |
| 61–120 day delinquency rate | (`dq61_90` + `dq91_120`) ÷ `end_balance` | `dq61_90`, `dq91_120`, `end_balance` |
| 31–120 day delinquency rate | (`dq31_60` + `dq61_90` + `dq91_120`) ÷ `end_balance` | all three buckets, `end_balance` |
| Delinquency by borrower group | Same rate, within a group (for example a credit-score band) | Same pool-level inputs as the rate |

- Any input `held` or `not_reconciled` → the derived metric is `held / INPUTS_NOT_RECONCILED`, and the record lists which inputs.
- Any input `no_comparable_evidence` (and none held or not reconciled) → the derived metric is `no_comparable_evidence`.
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
| CarMax 2019-1, Jul 2022 | `end_balance` | 234,466,608.75 | 234,449,903.54 | +16,705.21 | not_reconciled / VALUE_MISMATCH |
| | `begin_balance` | 250,598,893.93 | 250,598,410.03 | +483.90 | not_reconciled / VALUE_MISMATCH |
| | `dq31_60` | 8,500,588.72 | 8,500,588.72 | 0.00 | reconciled / EXACT |
| | `dq61_90` | 4,497,311.55 | 4,497,311.55 | 0.00 | reconciled / EXACT |
| | `dq91_120` | 1,020,870.61 | 1,020,870.61 | 0.00 | reconciled / EXACT |
| | `charged_off` | 781,036.60 | 579,276.90 | +201,759.70 | not_reconciled / VALUE_MISMATCH |
| | 61–120 day rate | | | | held / INPUTS_NOT_RECONCILED (`end_balance`) |
| Ally 2019-1, Feb 2019 | all six | not calculated | not read | | held / PERIOD_MISMATCH (loan file period 12-31-2018) |

**Totals:** Santander 6 reconciled, 0 held. CarMax 3 reconciled, 3 not reconciled. Ally 0 reconciled, 6 held.

The Santander breakdown by credit-score band (61–120 days late, share of balance) runs from 1.63% for 700+ to 5.23% for scores below 550, with 5.67% in the "no score" group.

### 6.2 Synthetic edge cases

Each case is a small hand-made loan file and report (`is_synthetic: true`), built so the right answer is known before the code runs. Each one tests a single rule.

| ID | Case | Set-up | Expected result |
| --- | --- | --- | --- |
| S1 | Missing value | One loan's ending balance is null | `end_balance` and the three buckets held / INPUT_INCOMPLETE; `begin_balance`, `charged_off` checked normally |
| S2 | Duplicate loan ID | The same `assetNumber` appears twice | All six held / AUDIT_FAILED; no totals calculated |
| S3 | Report line not found | The report omits the "61 to 90 days" line | `dq61_90` no_comparable_evidence / LINE_NOT_FOUND; the other five checked normally |
| S4 | Days-late missing on a loan in the pool | No zero-balance code, `currentDelinquencyStatus` null (any balance, $0 included) | All three buckets held / INPUT_INCOMPLETE; both balances and `charged_off` checked normally; delinquency rate held |
| S5 | Days-late missing on a loan that left the pool | Zero-balance code set, status null | No effect; the loan cannot be in any bucket |
| S6 | Bucket edges | Loans at 30, 31, 60, 61, 90, 91, 120, 121 days | 31 and 60 in `dq31_60`; 61 and 90 in `dq61_90`; 91 and 120 in `dq91_120`; 30 and 121 in none |
| S7 | Rounded report, within tolerance | Ours 1,234,567.40, printed `1,234,568` | reconciled / ROUNDED |
| S8 | Rounded report, just outside | Ours 1,234,565.99, printed `1,234,568` (difference 2.01) | not_reconciled / VALUE_MISMATCH |
| S9 | Rounded but small amount | Ours 998.60, printed `999` | not_reconciled / VALUE_MISMATCH (below $1,000 needs exact) |
| S10 | Printed with cents, off by one cent | Ours 500,000.01, printed `500,000.00` | not_reconciled / VALUE_MISMATCH |
| S11 | Dash means zero | Printed `–`; ours 0.00 / ours 12.00 | reconciled / EXACT; not_reconciled / VALUE_MISMATCH |
| S12 | Negative in parentheses | Printed `(1,250.00)`, ours −1,250.00 | reconciled / EXACT (not read as +1,250.00) |
| S13 | Field absent | No `chargedoffPrincipalAmount` in any loan | `charged_off` no_comparable_evidence / FIELD_ABSENT, not $0.00 |
| S14 | Lender not supported | A lender with no named lines | All six no_comparable_evidence / NOT_SUPPORTED |
| S15 | Wrong month | File period 12-31-2018, 10-D month 2019-02 | All six held / PERIOD_MISMATCH (mirrors the real Ally case) |
| S16 | Empty file / no period | Zero loans; or loans with no period field | All six held / AUDIT_FAILED |
| S17 | Charge-off mismatch only | Balances and buckets match; charge-off off by $10 | Only `charged_off` held; the other five reconciled; rate published |
| S18 | Review does not release | Analyst records "looks fine" on a held figure | Status stays held |
| S19 | Late loans in the pool (rules-v2) | A: 45 days, $500, no code; B: 45 days, $0, no code; C: 45 days, $0, zero-balance code; report 2 loans, $500 | `late_count` 2, `late_balance` $500: reconciled / EXACT |
| S20 | CarMax late loan below $0, provisional value matches | A: 45 days, $500; B: 45 days, −$20; report 2 loans, $480, 48% of $1,000 | All three held / DEFINITION_UNRESOLVED; diagnostics 2 / $480 / 48% (counted) and 1 / $500 / 50% (left out) |
| S21 | Same loans, Ally | As S20, Ally report 2 loans, $480, 48% | All three reconciled (Ally's reports fit rules-v2, §2.3) |
| S22 | CarMax loan below $0 that is not late | A: 45 days, $500; E: on time, −$20; report 1 loan, $500, 50% | All three reconciled; `pool_check` held |
| S23 | AmeriCredit empty days-late on a repossessed car | A: 31 days, $100; R: empty days-late, $900, repossessed; report 1 loan, $100 | `late_count`, `late_balance` reconciled, the reason names R; the same loans at another lender are held / INPUT_INCOMPLETE |
| S24 | Pool bought back by the seller | Loan file still lists a late loan; report line 6 "Seller's Exercise of 10% Option" $127,981,001, end balance $0, 0 late loans | All three no_comparable_evidence / NOT_COMPARABLE, both values kept, line 6 quoted |
| S25 | Report pool $0 without a buy-back line | B: 45 days, $0, no code; report 0 loans, $0, pool $0, no buy-back line | `late_count` not_reconciled / VALUE_MISMATCH, `late_balance` reconciled, `late_share` no_comparable_evidence / NOT_COMPARABLE (nothing to divide by); month failed |
| S26 | Same, with an empty days-late field | A: 45 days, $100; D: empty days-late, $100; report as S25 | `late_count`, `late_balance` held / INPUT_INCOMPLETE, the reason names D; month held |

S19–S22, S25 and S26 are tests in `tests/test_evidence.py`, S23–S24 in `tests/test_lender_notes.py`; every status also makes an exact round trip through Parquet in `tests/test_contracts.py`.

**Pass condition:** every case produces exactly the expected status and reason code for every metric. Target 26 of 26.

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
| 1 | Missing sums become 0 (`coalesce(..., 0)`, `float(v or 0)`) | Missing field → no_comparable_evidence; missing values → held (§5.2) | A file without charge-off data would look like a $0 charge-off month |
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
| Metric pass rate (per metric) | Checks for metric *m* reconciled | Checks for *m* that were reconciled, not reconciled or held | Reported, no target |
| Hold reason mix | Held checks with reason *r* | All held checks | Reported |
| Coverage | Trust-months with a check record | Trust-months in the frozen support matrix | 100% |
| Unavailable rate | Unavailable checks | All checks | Reported |
| Rule test pass rate | Synthetic cases with every expected status and code | Synthetic cases (§6.2) | 22 of 22 |
| Real-case regression | Real-case checks matching §6.1 | 18 real checks (3 cases × 6) | 18 of 18 |
| Group coverage | Balance in groups with a known value | Total balance in the breakdown | Reported with every group result |

**About the prototype figure.** The feasibility run (`final-project/reports/RESULTS.md`) used a looser rule than `rules-v1`: a month passed if the reporting period matched, both pool balances matched, and at least 2 of the other 4 dollar totals matched. For Ally, the ending balance matched only under a second, labeled definition in 122 months. So 497 of 599 does **not** mean all six metrics reconciled, and it cannot be compared directly with the `rules-v1` rate.

### 9.2 Application and agent

| KPI | Numerator | Denominator | Target |
| --- | --- | --- | --- |
| Leak rate | Values that are not `reconciled` shown as verified in the UI, exports or agent answers | All values shown | 0 |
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
| Dec 11, 2026 | `rules-v2`: late = more than 30 days late and no zero-balance code, any balance (§2.2); lender evidence and confidence (§2.3); CarMax loans below $0 held / `DEFINITION_UNRESOLVED` (§2.3); the missing days-late hold applies to every loan in the pool (§5.2); statuses `not_reconciled`, `no_comparable_evidence` (was `unavailable`) and `reported`; codes `NOT_COMPARABLE`, `DEFINITION_UNRESOLVED`, `REPORTED_ONLY`; `VALUE_MISMATCH` and `LINE_NOT_FOUND` move out of `held`; late-loan report lines (§3); S19–S22; shared record `contracts/evidence.py` | PR #32 review (Lokesh, Dec 11): one late-loan rule, one shared evidence record, an explicit CarMax exception |
| Dec 13, 2026 | rules-v2 code revisions e7 and e8 (`pipeline/evidence.py`): an AmeriCredit empty days-late field on a repossessed car is known, not missing (§2.3, §5.2); a report that says the seller bought back the pool (buy-back line above $0, end balance $0, loan-file pool above $0) is `no_comparable_evidence / NOT_COMPARABLE`, not `not_reconciled`; a $0 pool alone is not enough (§2.3); every record names its trust's prospectus rule for a missed payment (§2.3); S23–S26 | PR #43 (lender field notes) and PR #44 (prospectus rules, buy-back months; review by Lokesh, Dec 14) |
