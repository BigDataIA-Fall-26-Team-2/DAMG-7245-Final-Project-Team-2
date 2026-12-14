"""What each lender's own field notes say about the loan-file fields our numbers use.

Every trust files an Ex. 103 next to its loan file: the lender's notes on how it fills each field. We read them by
hand and keep what they say in data/reference/lender_field_notes.csv, one row per lender and field, with the exact
words and the filing they come from. A rule may depend on a lender's notes only through this table, so each such rule
points at a written source, and a lender whose notes say nothing keeps the strict default.

Everyday picture: an attendance sheet with a few empty rows. If the teacher's note at the bottom says "empty = the
student has left the school", the empty rows are known. Without such a note they stay unknown.

Columns: lender, field, item (Reg AB item number), notes_say (word for word), blank_means ("not stated" when the notes
do not say), source (file and accession).
"""
import csv
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def load(path=None):
    with open(path or config.LENDER_NOTES, encoding="utf-8", newline="") as f:
        return tuple(csv.DictReader(f))


def note(lender, field, path=None):
    """The row for this lender and field, or None when nobody has read it yet."""
    return next((r for r in load(path) if r["lender"] == lender and r["field"] == field), None)


def blank_days_late_is_repossessed(lender, path=None):
    """The lender's note when it says an empty days-late field (currentDelinquencyStatus) means the car was
    repossessed; otherwise None (the empty field stays unknown). AmeriCredit is the only one of our four lenders whose
    notes say so (Ex. 103 item 3(f)(25))."""
    r = note(lender, "currentDelinquencyStatus", path)
    return r if r and "repossessed" in (r["blank_means"] or "").lower() else None
