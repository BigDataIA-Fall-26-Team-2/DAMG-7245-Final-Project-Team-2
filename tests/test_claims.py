"""Checks on the labeled claim set. Run: pytest -q"""
from collections import Counter
from validation.claims import load, grade


def test_sixty_claims_with_unique_ids():
    claims = load()
    assert len(claims) == 60 and len({c.id for c in claims}) == 60


def test_all_four_verdicts_present():
    counts = Counter(c.expected for c in load())
    assert set(counts) == {"supported", "contradicted", "ambiguous", "insufficient_evidence"}
    assert min(counts.values()) >= 10


def test_one_third_dev_two_thirds_held_out():
    counts = Counter(c.split for c in load())
    assert counts == {"dev": 20, "held_out": 40}


def test_every_label_agrees_with_the_evidence():
    bad = [(c.id, c.expected, grade(c)) for c in load() if grade(c) != c.expected]
    assert bad == []


def test_key_traps_are_covered():
    notes = " ".join(c.note for c in load())
    for trap in ("wrong month", "wrong direction", "percent or percentage points", "other trust", "net change"):
        assert trap in notes
