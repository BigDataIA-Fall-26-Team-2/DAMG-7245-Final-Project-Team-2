# Reviewer test (README 5.7, row 15)

Owner: Dhruvi. Question: do reviewers catch more errors, raise fewer false alarms and finish faster
when they check a memo with the claim checker than by hand?

## Materials
- `samples/reviewer_memos.json`: memos A and B, CarMax 2019-1, June-July 2022. Each has 8 sentences:
  5 correct and 3 planted errors of the same kinds (wrong month, wrong direction, digits swapped).
  The answer key is checked against the filing numbers (`python -m validation.reviewer_test check`).
- Reviewer sheets: `python -m validation.reviewer_test sheet A` (and `B`). They show no answers.
- Tool output: `python -m validation.reviewer_test assist B --evidence <evidence.parquet>`
  (the claim checker, rules only, on the pipeline's evidence records).

## Session (about 30 minutes per reviewer)
1. Each reviewer does both memos: one by hand, one with the tool.
   Odd-numbered reviewers: memo A by hand, then memo B with the tool.
   Even-numbered reviewers: memo B by hand, then memo A with the tool.
2. By hand: the sheet and the two servicer reports only.
   With the tool: the sheet, the reports and the tool output for that memo.
3. The reviewer marks every sentence they think is wrong. Time each memo from start to finish (phone stopwatch).
4. Record one row per memo in `samples/reviewer_results.csv`:
   `reviewer,memo,mode,minutes,flagged` with flagged ids separated by `;` (e.g. `A3;A6`).
   Reviewers are numbered (r1, r2, ...), not named.
5. Reviewers have not seen this answer key or the labeled claim set beforehand.

## Results
`python -m validation.reviewer_test score validation/samples/reviewer_results.csv` prints the table
for README section 9: missed errors, false alarms, minutes per memo (mean and median) and the number of sessions.

## Limits
- Small sample (team members and a few volunteers); results describe this group, not reviewers in general.
- Team members know the project, so they are not typical reviewers; this is noted with the results.
- Each reviewer sees both memos, so the second memo may be faster from practice; the A/B swap
  spreads this across both modes but does not remove it.
