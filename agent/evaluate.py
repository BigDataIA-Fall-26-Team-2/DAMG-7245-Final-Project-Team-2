"""Grade the claim checker against the labeled claim set (README 5.7 "How the AI is graded").

A Python script compares each structured field and the verdict with the hand label; no model grades
another model. Use the dev split while building; run held_out once, after the rules and prompts
are frozen, so the reported accuracy comes from wording not used to build them.

The labels (validation/samples/claim_set.json) are kept as written; their unit "count" is read as
the shared record's "loans". Evidence comes from the evidence Parquet written by pipeline/evidence.py.
In CI, tests/test_claim_rules.py runs the same scoring on records built in code.

Without --live the score is rules only and no model is called. With --live each sentence goes through
check_claim: rules first, then the claim agent (AnthropicModel) for sentences the rules cannot read.
A live run costs money, so it needs --live and ANTHROPIC_API_KEY; calls are logged to
logs/model_calls.jsonl (gitignored, no prompt text).

Run from the repo root:
    python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet               (dev split)
    python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet --split held_out
    python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet --live        (rules + model)
"""
import argparse
from collections import Counter
from decimal import Decimal

from validation.claims import load

from . import rules
from .check import check_claim
from .evidence_store import EvidenceStore
from .model_client import LOG_PATH, AnthropicModel, CallLog, ModelClient, ModelUnavailable
from .schemas import MemoContext
from .verdict import decide

CARMAX = MemoContext(cik="1762278", trust="CarMax 2019-1", lender="CarMax", period="2022-07")
FIELDS = ("measure", "kind", "period", "from_period", "to_period", "direction", "value", "unit")
APPROVED = {"late_count", "late_balance", "late_share", "delinquency"}
LABEL_UNITS = {"count": "loans"}               # label vocabulary -> shared record vocabulary


def label_fields(c) -> dict:
    """A labeled claim's structured fields in the agent's vocabulary."""
    label = c.model_dump(include=set(FIELDS))
    if label["measure"] not in APPROVED:
        label["measure"] = None                  # the schema has no unapproved measures
    label["unit"] = LABEL_UNITS.get(label["unit"], label["unit"])
    return label


def _claims(split: str):
    return [c for c in load() if split == "all" or c.split == split]


def rules_only(split: str, store: EvidenceStore, ctx: MemoContext = CARMAX) -> list[dict]:
    """One row per labeled sentence: the rules' reading, the verdict and the label."""
    rows = []
    for c in _claims(split):
        claim = rules.read(c.text, ctx)
        verdict = decide(claim, ctx, store).verdict if claim else "insufficient_evidence"
        label = label_fields(c)
        got = claim.model_dump(include=set(FIELDS)) if claim else None
        rows.append({"id": c.id, "text": c.text, "expected": c.expected, "verdict": verdict,
                     "mapped": claim is not None,
                     "fields_ok": got is not None and all(got[f] == label[f] for f in FIELDS)})
    return rows


def with_model(split: str, store: EvidenceStore, model: ModelClient, log: CallLog,
               ctx: MemoContext = CARMAX) -> list[dict]:
    """One row per labeled sentence through check_claim (rules first, then the claim agent)."""
    rows = []
    for c in _claims(split):
        r = check_claim(c.text, ctx, store, model=model, log=log)
        rows.append({"id": c.id, "text": c.text, "expected": c.expected, "verdict": r.verdict.verdict,
                     "to_model": r.source != "rules", "clarify": r.status == "clarify",
                     "manual_review": r.manual_review})
    return rows


def _score(rows: list[dict], title: str) -> None:
    n = len(rows)
    right = sum(r["verdict"] == r["expected"] for r in rows)
    print(f"\n{title}: {right}/{n} verdicts correct ({right / n:.0%})")


def _misses(rows: list[dict]) -> None:
    print("  Expected verdicts:", dict(Counter(r["expected"] for r in rows)))
    for r in rows:
        if r["verdict"] != r["expected"]:
            print(f"  MISS #{r['id']:<3} expected {r['expected']:21} got {r['verdict']:21} {r['text']}")


def report(rows: list[dict], split: str) -> None:
    n = len(rows)
    _score(rows, f"Rules only, {split} split")
    print(f"  Mapped by rules: {sum(r['mapped'] for r in rows)}/{n}; "
          f"all fields equal to the label: {sum(r['fields_ok'] for r in rows)}/{n}")
    _misses(rows)


def report_live(rows: list[dict], log: CallLog, split: str) -> None:
    n = len(rows)
    calls = [c for c in log.records if c.event == "call"]
    cost = sum(Decimal(c.cost_usd) for c in calls if c.cost_usd)
    _score(rows, f"Rules + model, {split} split")
    print(f"  Sent to the model: {sum(r['to_model'] for r in rows)}/{n} "
          f"(clarifying questions: {sum(r['clarify'] for r in rows)})")
    print(f"  Manual review: {sum(r['manual_review'] for r in rows)}/{n}")
    print(f"  Model calls: {len(calls)}; cost: ${cost} (logged to {log.path})")
    _misses(rows)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", required=True, help="evidence.parquet written by pipeline/evidence.py")
    p.add_argument("--split", choices=["dev", "held_out", "all"], default="dev")
    p.add_argument("--live", action="store_true", help="rules, then the real model (costs money)")
    args = p.parse_args(argv)
    store = EvidenceStore.from_parquet(args.evidence)
    if not args.live:
        report(rules_only(args.split, store), args.split)
        return
    try:
        model = AnthropicModel()
    except ModelUnavailable as e:
        p.error(f"--live needs the real model: {e}")
    log = CallLog(path=LOG_PATH)
    report_live(with_model(args.split, store, model, log), log, args.split)


if __name__ == "__main__":
    main()
