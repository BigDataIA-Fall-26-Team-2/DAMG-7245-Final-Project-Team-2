# AI Engineering Log: Shravya Ushake

Role: AI Engineer, Team 2, "Read the Loans".
Sources: [usage.md](usage.md) (one row per session), git history and PR comments. Token counts and costs are unknown unless stated; the tools did not report them.

Each entry covers: tool and task; what the AI contributed; how it was verified; what I changed and why; a failure, limitation or uncertainty; confidence; and my responsibility statement.

---

## 1. Proposal (feature/proposal, 2026-12-04 to 2026-12-07)

**Work:**
- README sections 6 (plan and timeline), 8 (risks), 9 (outcomes and KPIs) and 10 (token and cost report). Commits b623af8, e80034e, 7cf1b54.
- `notebooks/memo_review_demo.ipynb` (ef78f65).
- The Codelab: claat export to `docs/read-the-loans/` for GitHub Pages (fa01955, 48e4e29, 92ca28b).
- Video scripts for my slides 8–9 (not in the repo).

- **Tool/model and task:** Claude (claude.ai chat; model version not recorded) as a writing and coding assistant. These sessions are not in usage.md, which started on 2026-12-06. Inside the notebook, the app's model is Claude Haiku 5.5 through litellm. It is used only as a fallback that reads which measure and direction a sentence means.
- **What the AI contributed:**
  - drafted README sections 6, 8, 9 and 10;
  - helped me build and run the demo notebook;
  - walked me through the claat export and GitHub Pages publishing;
  - drafted the video scripts for my slides 8–9.
- **How it was verified:**
  - **Certificate figures:** the notebook downloads each certificate and checks that every hand-recorded figure appears in it.
  - **Parquet conversion:** it is checked against the XML by record counts, unique IDs, every field on 5 sampled loans, and the balance total.
  - **Evaluation:** a 9-sentence demo evaluation (9/9 correct, the LLM called once).
  - **Codelab:** I opened the published GitHub Pages link, checked the title, the steps and the video link, and re-exported after the fixes.
- **What I changed and why:**
  - **README:**
    - edited the AI drafts and adjusted their wording;
    - restored the "Token and cost report" items in section 10 after they were lost (b623af8);
    - made the section 10 summary point to 10.1 to 10.6 (e80034e).
  - **Codelab:**
    - fixed the blank title by applying the Title style before the claat export;
    - replaced a duplicate video link with one "Watch the proposal video" link (48e4e29, 92ca28b).
  - **Video:** edited the scripts and recorded the video myself.
- **Failure / limitation:**
  - The notebook's own output shows the pool balance does not reconcile: 250,598,410.03 reported vs 250,598,893.93 from the loan file.
  - 15,272 (June) and 16,094 (July) loans have no days-late value.
  - The 9/9 is a demo-sized set, not a result.
  - The notebook's Ask the Data SQL used CASE in its output. The final guard (section 3 of this log) now blocks that, because a CASE in the output can return a number the model made up.
  - The cost figures in section 10 are an estimate marked "confirm before use".
- **Confidence:** medium. The notebook checks are reproducible. The proposal estimates are planning numbers, not measurements.
- **Responsibility:** I can explain, modify, test and defend these sections, the notebook and the Codelab.

---

## 2. #16 Memo claim checker (PR #35, merged 2026-12-14)

**Work:** check a memo sentence against verified evidence. Rules read the sentence first; the model is used only when the rules cannot. Python decides the verdict, and fixed templates suggest wording.

- **Tool/model and task:** Claude Code (cloud session, then CLI) with Claude Opus 5.5 for coding support. The app's own model is Claude Haiku 5.5 through the Anthropic SDK.
- **What the AI contributed:**
  - planned and drafted the schemas, the evidence store, the rules, the verdict and the evaluation script (19770ce, 6cfd601);
  - fixes for Guna's 8 rule bugs (2101190);
  - the model client with FakeModel, budgets and a call log (468eb51, 7b1690d);
  - the switch to the shared `EvidenceRecord` (8e07e96);
  - the tool-calling agent, `check_claim` and template wording (303004f);
  - fixes for Lokesh's negation and threshold findings (ac4d917);
  - tests for each step.
- **How it was verified:**
  - Every review sentence from Guna and Lokesh is a test with its expected verdict.
  - New tests were run against the old code first: 23 failed before Lokesh's fixes.
  - Final state: 345 passed, 3 skipped, with and without the `anthropic` package.
  - Dev split of the labeled claim set: 14/20, checked miss by miss.
  - SDK parameter names were checked against the installed anthropic 2.20.0.
  - Lokesh re-ran his reproductions and approved before merging.
- **What I changed and why:**
  - I chose the meaning of the edge cases: "30+ days" counts as the approved late measure (a labelled assumption); "rose to X" checks both the level and the direction; "did not increase" means "not up"; "more than 60/90 days" gives insufficient evidence.
  - I chose thinking off, call logs gitignored, and caching left for later.
  - I set a --evidence PATH flag for real runs.
  - I asked for one shared `model_client.py`, edited only on #16 and copied byte-for-byte to #15.
- **Failure / limitation:**
  - Two review rounds found real bugs that a green test suite had missed. Guna found 8 rule bugs; Lokesh found that "did not increase" was scored as supported, and that "more than 60 days" was mapped to the 30-day count.
  - At merge time there was no live model run and no held-out run, and the 6 dev misses were claims 12, 15, 18, 27, 36 (measures not approved yet) and claim 9. The live dev and held-out runs are now done; see section 5.
  - Values are compared at CarMax's printed decimals only.
- **Confidence:** high for the rules and the verdict on the tested sentences. For the model path, see the live results in section 5.
- **Responsibility:** I can explain, modify, test and defend this code.

---

## 3. #15 Ask the Data (PR #41, merged 2026-12-14)

**Work:** a plain-English question becomes one SQL query. A guard checks it, and it runs over three approved read-only views.

- **Tool/model and task:** Claude Code (CLI) with Claude Opus 5.5. The app's own model is Claude Haiku 5.5.
- **What the AI contributed:**
  - the first version (cde4f2f): the DuckDB store with 3 views, the sqlglot guard, `ask()` with one repair attempt and a 10k/1k-token budget, the grader, and FakeModel tests;
  - entering my 10 dev questions and their reference SQL, plus a fairer grader (336d17b);
  - the fixes for Lokesh's first review: WITH names resolved by scope, lineage grounding, and `_evidence` dropped from the store (e708282);
  - the fixes for his second review: a strict allowlist of output shapes, `evidence_id` required for every verified value shown, and evidence IDs for aggregates (0fef0b9);
  - the main merge (bf6791e).
  - the fix for his third review (a P2) (d744d63): window functions are blocked everywhere in the query, and a month-to-month change uses a self-join that selects both months' evidence IDs.
- **How it was verified:**
  - Parser behaviour was probed with sqlglot and DuckDB before the guard was written.
  - Lokesh's exact attack queries are tests.
  - New tests were run against the old code first: 17 failed (first round) and 61 failed (second round).
  - All reference queries pass the guard.
  - Full suite after the last fix: 557 passed, 2 skipped. The 1 failure also fails on clean main on my machine (a pyarrow issue).
- **What I changed and why:**
  - I wrote the 10 dev questions and their reference SQL, and chose the views (value = reported_value) and LIMIT 100.
  - For the second review, I chose a strict allowlist over detecting clever tricks, because an allowlist is easier to reason about and to defend.
  - I made three decisions there: `evidence_id` is required, max − min stays blocked, and there is a 1,000-record cap.
- **Failure / limitation:**
  - My first guard let a nested WITH read the internal table.
  - The guard also showed a made-up constant (999999) as a verified answer, including when it was hidden in a CASE or in `value * 0 + 999999`.
  - The guard checks where each value comes from, not whether the query answers the right question (for example, the wrong month in WHERE).
  - An aggregate with exactly 100 groups is refused as too broad.
  - PR CI failed until #42 merged (2026-12-14). The live dev run is now done; see section 5.
- **Confidence:** medium-high for the guard against the tested attacks. Lokesh re-reviewed it and merged it on 2026-12-14. For answer quality, see the live dev run in section 5.
- **Responsibility:** I can explain, modify, test and defend this code.

---

## 4. #42 CI fix (merged 2026-12-14)

**Work:** install sqlglot in CI and run tests on `agent/**` changes (4fb958f).

- **Tool/model and task:** Claude Code (CLI) with Claude Opus 5.5.
- **What the AI contributed:** found that CI did not install sqlglot and did not run on `agent/**` changes, and edited the workflow and `environment.yml`.
- **How it was verified:** tests run in a clean virtual environment; Lokesh reviewed it; the checks on #42 pass.
- **What I changed and why:** I kept the CI change out of the #16 branch and in a small PR of its own. When the install step was described as "same packages as environment.yml", I added sqlglot to `environment.yml` too, so that description stays true.
- **Failure / limitation:**
  - After #40 merged, the workflow conflicted with main. Lokesh resolved it (bdfbf53), so the last pusher is him, and GitHub needs another reviewer.
  - Approved by Lokesh and Guna; merged on 2026-12-14.
- **Confidence:** high. It is a small change and the checks pass.
- **Responsibility:** I can explain, modify, test and defend this change.

---

## 5. Final evaluation (#26) and PR #54 (open)

**Work:** a `--live` option for `agent/evaluate.py` (7a7a796), live runs on the real evidence, and a results page, `docs/evaluation/agent-results.md` (b30750f). Branch `shravya/eval-live`, PR #54.

- **Tool/model and task:** Claude Code (CLI) with Claude Opus 5.5 for coding support. The evaluated model is Claude Haiku 5.5 through the Anthropic API; I ran the live runs myself.
- **What the AI contributed:**
  - the `--live` option: each sentence goes through `check_claim` (rules first, then the model agent), and the run prints verdict accuracy, sentences sent to the model, manual-review count, model calls and cost; without `--live` it stays rules only; 4 FakeModel tests;
  - found the evidence file in S3 (read-only listing) and downloaded it to `data/curated/evidence/` (gitignored);
  - found that pyarrow 19 cannot read the file (written by pyarrow 26.0.1), so the runs use `.venv` with pyarrow 26.0.1;
  - a rules-only run on the real evidence that showed claim #57's label was out of date;
  - the main merge (da9978f) and the results page, with the figures checked against `logs/model_calls.jsonl`.
- **How it was verified:**
  - The 4 new tests fail on the previous `evaluate.py` and pass on the change; 589 tests pass in `.venv`. Four API test files need packages `.venv` does not have and run only in CI.
  - Rules-only runs on the real evidence, after the merge: dev 14/20, held-out 32/40, matching the page.
  - Live runs (claim checker dev twice, held-out once; Ask the Data dev once): 17 model calls in the log, about $0.005 in total.
  - Results: claim checker held-out 33/40 with rules + model (32/40 rules only), 0 wrong "supported", and every miss is an unapproved measure (pool balance, newly late, 31–60 day bucket). Dev 15/20. Ask the Data dev 10/10.
- **What I changed and why:**
  - I kept the latency from the call log (median 1.00 s, p95 about 1.81 s) after Claude Code found that my percentile numbers were off by one position.
  - I reported the #57 label problem to Dhruvi; she found #50 herself while fixing it, and both were fixed in #52. I merged main so the branch uses the corrected claim set.
  - I asked a teammate for a blind test set, so the next held-out set is not written by me or an AI session.
- **Failure / limitation:**
  - The held-out set is not fully blind: the AI coding session saw those sentences while the rules were being built.
  - Ask the Data has no held-out question set yet, so 10/10 is a dev result only.
  - Costs come from the price table in `agent/model_client.py`, not yet checked against Anthropic's pricing page.
  - Small samples: one sentence is 5 points on dev and 2.5 on held-out.
- **Confidence:** high that the reported numbers are reproducible (commands and call log). Medium for how well they generalise, until a blind set is scored.
- **Responsibility:** I can explain, modify, test and defend this code and these results.

**Also: review of Lokesh's PR #53 (Ask the Data tab).** Claude Code reviewed it read-only in a temporary worktree: 622 Python tests and 7/7 frontend tests passed, and the build passed. I posted a review comment asking for persistent cost logging, a decision on viewer access, number formatting and a clearer suggested question. Lokesh preferred to keep Ask the Data open to viewers for read-only questions; he took the UI fixes and `CallLog` logging. I agreed and replied that `ask()` already limits every question to one read-only SELECT on the three approved views, with no write or approval actions and a hard budget (3 model calls, 10k/1k tokens, 30 s), while role checks stay at the API boundary. No daily quota has been agreed yet; I suggested tracking one in a separate issue.
