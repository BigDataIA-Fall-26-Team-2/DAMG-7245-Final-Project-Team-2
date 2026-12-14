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
  - No live model run yet. The held-out split has not been run. The 6 dev misses remain: claims 12, 15, 18, 27, 36 (measures not approved yet) and claim 9.
  - Values are compared at CarMax's printed decimals only.
- **Confidence:** high for the rules and the verdict on the tested sentences. Low to medium for the model path until a live dev run.
- **Responsibility:** I can explain, modify, test and defend this code.

---

## 3. #15 Ask the Data (PR #41, open)

**Work:** a plain-English question becomes one SQL query. A guard checks it, and it runs over three approved read-only views.

- **Tool/model and task:** Claude Code (CLI) with Claude Opus 5.5. The app's own model is Claude Haiku 5.5.
- **What the AI contributed:**
  - the first version (cde4f2f): the DuckDB store with 3 views, the sqlglot guard, `ask()` with one repair attempt and a 10k/1k-token budget, the grader, and FakeModel tests;
  - entering my 10 dev questions and their reference SQL, plus a fairer grader (336d17b);
  - the fixes for Lokesh's first review: WITH names resolved by scope, lineage grounding, and `_evidence` dropped from the store (e708282);
  - the fixes for his second review: a strict allowlist of output shapes, `evidence_id` required for every verified value shown, and evidence IDs for aggregates (0fef0b9);
  - the main merge (bf6791e).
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
  - PR CI failed until #42 merged (2026-12-14). No live model run yet.
- **Confidence:** medium-high for the guard against the tested attacks, medium for answer quality, until Lokesh re-reviews and a live dev run is done.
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
