# Agent evaluation results (#26)

Final evaluation of the memo claim checker (#16) and Ask the Data (#15), run on 2026-12-14.

## Setup

| Item | Value |
| --- | --- |
| Evidence | S3 snapshot `final-project/curated/evidence/evidence.parquet` (185,082 bytes, written 2026-12-14): 1,812 records, 12 trusts, 2019-01 to 2025-10 |
| Claim set | `validation/samples/claim_set.json` after PR #52: 20 dev and 40 held-out sentences, CarMax 2019-1 July 2022 memo |
| Model | Claude Haiku 5.5 (`claude-haiku-5-5`), prompts `claim-extract-v4` and `ask-sql-v3` |
| Scoring | A Python script compares each verdict or result with the hand label; no model grades another model |

## Claim checker

| | Dev (20) | Held-out (40) |
| --- | --- | --- |
| Rules only | 14/20 (70%) | 32/40 (80%) |
| Rules + model | 15/20 (75%) | 33/40 (82.5%) |
| Claims not about an unapproved measure | 15/15 | 32/32 |
| Wrong "supported" verdicts | 0 | 0 |
| Sentences sent to the model | 1 (2 calls: one repair after an invalid reply) | 3 (3 calls) |
| Manual review | 9 | 15 |
| Model cost | $0.0008 | $0.0011 |

Every remaining miss is a claim about a measure that is not approved yet, so the checker returns
"insufficient evidence" (manual review) instead of a verdict:

- Dev: #12, #18 (pool balance); #15 (cured loans); #27, #36 (newly late loans).
- Held-out: #13, #28, #31 (pool balance); #14 (newly late loans); #16, #17, #32 (31–60 day bucket).

The model fixed dev #9 (two percentages, no months) and held-out #41 ("More borrowers fell behind",
ambiguous). Held-out #53 and #59 also went to the model and kept their correct verdicts.

## Ask the Data

| | Dev (10 questions) |
| --- | --- |
| Correct | 10/10 (rows match the hand-written SQL; clarify and limitation questions return that status) |
| Model calls | 10 (one per question) |
| Cost | about $0.0003 per question ($0.0026 in total) |
| Model latency per call | median 1.00 s, p95 about 1.81 s, max 2.02 s |
| Tokens per question | about 2,100 input and 94 output |

Latency is the model call only, not the whole request. The latency and token numbers come from the local
call log `logs/model_calls.jsonl`, which is gitignored, so they cannot be re-checked from the repository.

## Caveats

- **Held-out is not fully blind.** The AI coding session saw the held-out sentences while the rules
  were being built. Blind sentences written by teammates are pending.
- **Held-out was run once** (rules + model). The dev split was run twice with the same result.
- **Costs use the price table in `agent/model_client.py`** ($0.10 / $0.50 per million input / output
  tokens). Check them against Anthropic's pricing page before quoting them.
- **Ask the Data has no held-out question set yet**, so 10/10 is a dev result only.
- Small samples: one sentence is 5 points on dev and 2.5 points on held-out.

## How to reproduce

Download the evidence snapshot to `data/curated/evidence/` (gitignored). The live runs need
`ANTHROPIC_API_KEY` and cost a few cents; calls are logged to `logs/model_calls.jsonl` (gitignored,
no prompt text).

```
python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet --live                     # dev
python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet --live --split held_out
python -m agent.evaluate_ask --evidence data/curated/evidence/evidence.parquet --live
```

Without `--live`, `agent.evaluate` gives the rules-only score and calls no model.
