"""Grade the claim checker against the labeled claim set (README 5.7 "How the AI is graded").

A Python script compares each structured field and the verdict with the hand label; no model grades
another model. Use the dev split while building; run held_out once, after the rules and prompts
are frozen, so the reported accuracy comes from wording not used to build them.

Run from the repo root:  python -m agent.evaluate            (rules only, dev split)
                         python -m agent.evaluate --split held_out
"""
import argparse
from collections import Counter

from validation.claims import load

from . import rules
from .evidence_store import EvidenceStore
from .schemas import MemoContext
from .verdict import decide

CARMAX = MemoContext(trust_id="1762278", trust="CarMax 2019-1", period="2022-07")
FIELDS = ("measure", "kind", "period", "from_period", "to_period", "direction", "value", "unit")
APPROVED = {"late_count", "late_balance", "late_share", "delinquency"}


def rules_only(split: str, ctx: MemoContext = CARMAX, store: EvidenceStore | None = None) -> list[dict]:
    """One row per labeled sentence: the rules' reading, the verdict and the label."""
    store = store or EvidenceStore.from_carmax_sample()
    rows = []
    for c in load():
        if split != "all" and c.split != split:
            continue
        claim = rules.read(c.text, ctx)
        verdict = decide(claim, ctx, store).verdict if claim else "insufficient_evidence"
        label = c.model_dump(include=set(FIELDS))
        if label["measure"] not in APPROVED:
            label["measure"] = None                  # the schema has no unapproved measures
        got = claim.model_dump(include=set(FIELDS)) if claim else None
        rows.append({"id": c.id, "text": c.text, "expected": c.expected, "verdict": verdict,
                     "mapped": claim is not None,
                     "fields_ok": got is not None and all(got[f] == label[f] for f in FIELDS)})
    return rows


def report(rows: list[dict], split: str) -> None:
    n = len(rows)
    right = sum(r["verdict"] == r["expected"] for r in rows)
    print(f"\nRules only, {split} split: {right}/{n} verdicts correct ({right / n:.0%})")
    print(f"  Mapped by rules: {sum(r['mapped'] for r in rows)}/{n}; "
          f"all fields equal to the label: {sum(r['fields_ok'] for r in rows)}/{n}")
    print("  Expected verdicts:", dict(Counter(r["expected"] for r in rows)))
    for r in rows:
        if r["verdict"] != r["expected"]:
            print(f"  MISS #{r['id']:<3} expected {r['expected']:21} got {r['verdict']:21} {r['text']}")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["dev", "held_out", "all"], default="dev")
    args = p.parse_args(argv)
    report(rules_only(args.split), args.split)


if __name__ == "__main__":
    main()
