"""Grade Ask the Data against hand-written reference SQL (README 5.7 stage 8: >= 85% correct, 0 unsafe run).

For each question in tests/fixtures/ask_questions.json, the reference SQL is run through the same
guard and store, and the agent's rows are compared with the reference rows (same_rows): the same
number of rows, and each reference column matched to a different result column so that the result,
read through those columns, gives exactly the reference rows. Extra result columns, column names and
column order are ignored; row order counts only if the reference query has a top-level ORDER BY.
So a reference that selects evidence_id requires it in the answer (README 5.6: answers cite their
sources). Clarify and limitation questions pass when the agent returns that status.

A live run calls the real model and costs money, so it needs --live and ANTHROPIC_API_KEY:
    python -m agent.evaluate_ask --evidence data/curated/evidence/evidence.parquet --live
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import sqlglot

from .ask import AskResult, ask
from .model_client import CallLog, LOG_PATH, ModelClient
from .sql_guard import DIALECT, run_guarded_sql
from .sql_store import SqlStore

QUESTIONS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ask_questions.json"
PLACEHOLDER = "TODO"


def load_questions(path: Path = QUESTIONS, split: str = "dev") -> list[dict]:
    """Questions for one split, leaving out placeholders not yet written."""
    rows = json.loads(Path(path).read_text())
    return [q for q in rows if q["split"] == split and PLACEHOLDER not in (q["question"], q["reference_sql"])]


def _ordered(sql: str) -> bool:
    tree = sqlglot.parse_one(sql, read=DIALECT)
    return tree.args.get("order") is not None


def same_rows(got: list[list], want: list[list], ordered: bool) -> bool:
    """True when every reference column's values appear, row by row, in a distinct result column."""
    if len(got) != len(want):
        return False
    if not want:
        return True                                   # both empty
    n_ref, n_got = len(want[0]), len(got[0])
    want_t = [tuple(r) for r in want]

    def column(rows, i):
        values = [r[i] for r in rows]
        return values if ordered else Counter(values)

    # result columns whose values could be each reference column (same values, same order if ordered)
    options = [[c for c in range(n_got) if column(got, c) == column(want, j)] for j in range(n_ref)]

    def fits(mapping):
        rows = [tuple(r[c] for c in mapping) for r in got]
        return rows == want_t if ordered else Counter(rows) == Counter(want_t)

    def search(j, used):
        if j == n_ref:
            return fits(used)
        return any(search(j + 1, used + (c,)) for c in options[j] if c not in used)

    return search(0, ())


def grade(q: dict, result: AskResult, store: SqlStore) -> tuple[bool, str]:
    if q["expected"] != "answer":
        status = {"clarify": "clarify", "limitation": "limitation"}[q["expected"]]
        return result.status == status, f"expected {status}, got {result.status}"
    if result.status != "answered":
        return False, f"expected an answer, got {result.status} ({result.reason})"
    ref = run_guarded_sql(q["reference_sql"], store)
    if not ref.ok:
        return False, f"reference SQL did not run: {ref.blocked or ref.error}"
    ok = same_rows(result.rows, [list(r) for r in ref.rows], _ordered(q["reference_sql"]))
    return ok, "rows match" if ok else "rows differ"


def evaluate(questions: list[dict], store: SqlStore, model: ModelClient, log: CallLog | None = None) -> list[dict]:
    out = []
    for q in questions:
        result = ask(q["question"], store, model, log=log)
        ok, why = grade(q, result, store)
        out.append({"id": q["id"], "ok": ok, "why": why, "status": result.status})
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", required=True, help="evidence.parquet written by pipeline/evidence.py")
    p.add_argument("--questions", default=str(QUESTIONS))
    p.add_argument("--split", default="dev", choices=["dev", "held_out"])
    p.add_argument("--live", action="store_true", help="call the real model (costs money)")
    args = p.parse_args(argv)
    if not args.live:
        p.error("a run calls the real model and costs money: add --live to confirm")
    from .model_client import AnthropicModel
    questions = load_questions(Path(args.questions), args.split)
    if not questions:
        p.error("no finished questions in this split (all placeholders)")
    rows = evaluate(questions, SqlStore.from_parquet(args.evidence), AnthropicModel(), CallLog(path=LOG_PATH))
    right = sum(r["ok"] for r in rows)
    print(f"\nAsk the Data, {args.split}: {right}/{len(rows)} correct ({right / len(rows):.0%})")
    for r in rows:
        if not r["ok"]:
            print(f"  MISS {r['id']}: {r['why']}")


if __name__ == "__main__":
    main()
