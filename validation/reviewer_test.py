"""Reviewer test (README 5.7 row 15): people check comparable memos by hand and with the tool.

Two memos (A and B) about CarMax 2019-1, June-July 2022. Each has 8 sentences: 5 correct and 3 planted
errors of the same kinds (wrong month, wrong direction, digits swapped), so the memos are comparable.
Each reviewer checks one memo by hand and the other with the tool, timed. Half the reviewers do A by
hand and B with the tool; the other half the reverse, so neither memo always gets the tool.

We report, per mode (hand / tool): missed errors, false alarms, minutes per memo and the number of
sessions (sample size). The answer key is checked against the filing numbers by validation.claims.grade.

Commands (run from the repo root):
  python -m validation.reviewer_test sheet A            memo sheet for the reviewer (no answers)
  python -m validation.reviewer_test assist B --evidence data/curated/evidence/evidence.parquet
                                                        the tool's verdict for each sentence of memo B
  python -m validation.reviewer_test check              answer key agrees with the evidence
  python -m validation.reviewer_test score validation/samples/reviewer_results.csv
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean, median

from .claims import LabeledClaim, grade

HERE = Path(__file__).parent / "samples"
MEMOS = HERE / "reviewer_memos.json"
FILINGS = HERE / "carmax_2019_1_jun_jul_2022.json"
MODES = ("hand", "tool")


def load_memos(path: Path = MEMOS) -> dict[str, list[dict]]:
    return json.loads(path.read_text())["memos"]


def errors(memo: list[dict]) -> set[str]:
    """Ids of the planted errors in a memo."""
    return {s["id"] for s in memo if s["expected"] != "supported"}


def key_problems(memos: dict | None = None) -> list[str]:
    """Sentences whose answer key disagrees with the filing numbers (should be empty)."""
    memos = memos or load_memos()
    bad = []
    for sentences in memos.values():
        for s in sentences:
            fields = {k: v for k, v in s.items() if k not in ("error_type",)}
            got = grade(LabeledClaim(**{**fields, "id": 0, "split": "dev"}))
            if got != s["expected"]:
                bad.append(f"{s['id']}: key says {s['expected']}, evidence says {got}")
    return bad


def sheet(name: str) -> str:
    memo = load_memos()[name]
    months = json.loads(FILINGS.read_text())["months"]
    lines = [f"Memo {name}: CarMax 2019-1 loan performance, June-July 2022", "",
             "Mark every sentence that is WRONG. A late loan is still in the pool and more than 30 days past due.",
             "Late share = late balance as a percent of the end-of-month pool balance.", "",
             "Servicer reports (10-D Ex. 99.1):"]
    lines += [f"  {m}: {v['filing_url']}" for m, v in months.items()]
    lines += [""] + [f"  {s['id']}. {s['text']}" for s in memo]
    lines += ["", "Write down: start time, end time, and the ids you marked as wrong."]
    return "\n".join(lines)


def assist(name: str, evidence: str) -> str:
    """What a reviewer sees in the 'with the tool' session: the claim checker's verdict per sentence."""
    from agent.check import check_claim
    from agent.evaluate import CARMAX
    from agent.evidence_store import EvidenceStore

    store = EvidenceStore.from_parquet(evidence)
    out = [f"Memo {name}: claim checker results (rules only, no model)", ""]
    for s in load_memos()[name]:
        r = check_claim(s["text"], CARMAX, store)
        flag = " (check by hand)" if r.manual_review else ""
        out.append(f"{s['id']}. {s['text']}\n    -> {r.verdict.verdict}{flag}: {r.verdict.reason}")
        if r.suggested_wording:
            out.append(f"    suggested: {r.suggested_wording}")
    return "\n".join(out)


def score(rows: list[dict], memos: dict | None = None) -> dict:
    """rows: reviewer, memo, mode, minutes, flagged ('A3;A6'). -> totals per mode."""
    memos = memos or load_memos()
    out = {}
    for mode in MODES:
        sessions = [r for r in rows if r["mode"] == mode]
        missed = alarms = planted = correct = 0
        minutes = []
        for r in sessions:
            memo = memos[r["memo"]]
            wrong = errors(memo)
            flagged = {f.strip() for f in r["flagged"].split(";") if f.strip()}
            missed += len(wrong - flagged)
            alarms += len(flagged - wrong)
            planted += len(wrong)
            correct += len(memo) - len(wrong)
            minutes.append(float(r["minutes"]))
        out[mode] = {"sessions": len(sessions), "reviewers": len({r["reviewer"] for r in sessions}),
                     "missed_errors": missed, "planted_errors": planted,
                     "false_alarms": alarms, "correct_sentences": correct,
                     "mean_minutes": round(mean(minutes), 1) if minutes else None,
                     "median_minutes": round(median(minutes), 1) if minutes else None}
    return out


def table(result: dict) -> str:
    lines = ["| Mode | Sessions | Missed errors | False alarms | Minutes per memo (mean / median) |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for mode, r in result.items():
        if not r["sessions"]:
            continue
        lines.append(f"| {'By hand' if mode == 'hand' else 'With the tool'} | {r['sessions']} | "
                     f"{r['missed_errors']} of {r['planted_errors']} | {r['false_alarms']} of "
                     f"{r['correct_sentences']} correct sentences | {r['mean_minutes']} / {r['median_minutes']} |")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheet")
    s.add_argument("memo", choices=["A", "B"])
    a = sub.add_parser("assist")
    a.add_argument("memo", choices=["A", "B"])
    a.add_argument("--evidence", required=True)
    sub.add_parser("check")
    c = sub.add_parser("score")
    c.add_argument("results")
    args = p.parse_args(argv)
    if args.cmd == "sheet":
        print(sheet(args.memo))
    elif args.cmd == "assist":
        print(assist(args.memo, args.evidence))
    elif args.cmd == "check":
        bad = key_problems()
        n = sum(len(m) for m in load_memos().values())
        print(f"Answer key: {n - len(bad)}/{n} sentences agree with the evidence")
        for b in bad:
            print("  ", b)
    else:
        rows = list(csv.DictReader(open(args.results, newline="")))
        print(table(score(rows)))


if __name__ == "__main__":
    main()
