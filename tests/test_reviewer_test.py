"""Checks on the reviewer test kit (README 5.7 row 15). Run: pytest -q tests/test_reviewer_test.py"""
from collections import Counter

from validation.reviewer_test import errors, key_problems, load_memos, score, sheet, table


def test_answer_key_agrees_with_the_evidence():
    assert key_problems() == []


def test_memos_are_comparable():
    memos = load_memos()
    assert set(memos) == {"A", "B"}
    assert len(memos["A"]) == len(memos["B"]) == 8
    assert len(errors(memos["A"])) == len(errors(memos["B"])) == 3
    kinds = {name: Counter(s["error_type"] for s in m if s["error_type"]) for name, m in memos.items()}
    assert kinds["A"] == kinds["B"]                        # the same kinds of planted error
    assert Counter(s["measure"] for s in memos["A"]) == Counter(s["measure"] for s in memos["B"])


def test_reviewer_sheet_shows_no_answers():
    for name in ("A", "B"):
        text = sheet(name)
        assert "contradicted" not in text and "supported" not in text and "wrong month" not in text


def test_score_counts_missed_errors_false_alarms_and_minutes():
    rows = [{"reviewer": "r1", "memo": "A", "mode": "hand", "minutes": "12", "flagged": "A3;A6;A1"},
            {"reviewer": "r1", "memo": "B", "mode": "tool", "minutes": "5", "flagged": "B3;B5;B8"},
            {"reviewer": "r2", "memo": "B", "mode": "hand", "minutes": "10", "flagged": "B3"},
            {"reviewer": "r2", "memo": "A", "mode": "tool", "minutes": "4", "flagged": "A3; A6 ;A8"}]
    r = score(rows)
    assert r["hand"] == {"sessions": 2, "reviewers": 2, "missed_errors": 3, "planted_errors": 6,
                         "false_alarms": 1, "correct_sentences": 10, "mean_minutes": 11.0, "median_minutes": 11.0}
    assert r["tool"]["missed_errors"] == 0 and r["tool"]["false_alarms"] == 0 and r["tool"]["mean_minutes"] == 4.5
    assert "3 of 6" in table(r) and "With the tool" in table(r)
