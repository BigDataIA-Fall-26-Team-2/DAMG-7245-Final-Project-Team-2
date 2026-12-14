"""Grade the claim checker against the labeled claim set (README 5.7 "How the AI is graded").

A Python script compares each structured field and the verdict with the hand label; no model grades
another model. Use the dev split while building; run held_out once, after the rules and prompts
are frozen, so the reported accuracy comes from wording not used to build them.

The labels (validation/samples/claim_set.json) are kept as written; their unit "count" is read as
the shared record's "loans". Evidence comes from the evidence Parquet written by pipeline/evidence.py.
In CI, tests/test_claim_rules.py runs the same scoring on records built in code.

Run from the repo root:
    python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet               (dev split)
    python -m agent.evaluate --evidence data/curated/evidence/evidence.parquet --split held_out
"""
import argparse
from collections import Counter

from validation.claims import load

from . import rules
from .evidence_store import EvidenceStore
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


def rules_only(split: str, store: EvidenceStore, ctx: MemoContext = CARMAX) -> list[dict]:
    """One row per labeled sentence: the rules' reading, the verdict and the label."""
    rows = []
    for c in load():
        if split != "all" and c.split != split:
            continue
        claim = rules.read(c.text, ctx)
        verdict = decide(claim, ctx, store).verdict if claim else "insufficient_evidence"
        label = label_fields(c)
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
    p.add_argument("--evidence", required=True, help="evidence.parquet written by pipeline/evidence.py")
    p.add_argument("--split", choices=["dev", "held_out", "all"], default="dev")
    args = p.parse_args(argv)
    report(rules_only(args.split, EvidenceStore.from_parquet(args.evidence)), args.split)


if __name__ == "__main__":
    main()
