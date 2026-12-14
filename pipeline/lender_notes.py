"""What each lender's own field notes say about the loan-file fields our numbers use.

Every trust files an Ex. 103 next to its loan file: the lender's notes on how it fills each field. We read them by
hand and keep what they say in data/reference/lender_field_notes.csv, one row per lender and field, with the exact
words and the filing they come from. A rule may depend on a lender's notes only through this table, so each such rule
points at a written source, and a lender whose notes say nothing keeps the strict default.

Everyday picture: an attendance sheet with a few empty rows. If the teacher's note at the bottom says "empty = the
student has left the school", the empty rows are known. Without such a note they stay unknown.

Columns: lender, field, item (Reg AB item number), notes_say (word for word), blank_means ("not stated" when the notes
do not say), source (file and accession).

A second table, data/reference/trust_late_rules.csv, keeps what each trust's prospectus (424B5, filed once before
the trust's bonds are sold) says about WHEN a payment counts as missed. All four lenders count days late from the
contract's due date, but each decides differently when a short payment makes a loan late (CarMax: more than $50
short; AmeriCredit: less than 90% paid; Santander: "the required portion", amount not stated; Ally: not stated).
Within one lender our numbers mean what its report means; across lenders "late" is not exactly the same thing, so
every evidence record names its own trust's rule. One row per trust, because the rule can change between deals
(CarMax 2020-4 adds that the servicer may change its $50 amount). Columns: cik, trust, lender, missed_payment (plain
words), prospectus_says (word for word; empty when the prospectus does not say), filed, accession, url.
"""
import csv
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def load(path=None):
    with open(path or config.LENDER_NOTES, encoding="utf-8", newline="") as f:
        return tuple(csv.DictReader(f))


@lru_cache(maxsize=None)
def _late_rules(path=None):
    with open(path or config.LATE_RULES, encoding="utf-8", newline="") as f:
        return {r["cik"]: r for r in csv.DictReader(f)}


def late_rule(cik, path=None):
    """This trust's row of trust_late_rules.csv, or None when nobody has read its prospectus yet."""
    return _late_rules(path).get(str(cik).lstrip("0"))


def late_rule_words(cik, path=None):
    """One sentence for an evidence record: when a payment counts as missed for this trust, and where that is written."""
    r = late_rule(cik, path)
    if r is None:
        return ("When a payment counts as missed is the lender's own rule; this trust's prospectus has not been read "
                "for it yet")
    return (f"When a payment counts as missed is the lender's own rule ({r['lender']}: {r['missed_payment']}; "
            f"{r['trust']} prospectus, 424B5 filed {r['filed']}, {r['url']})")


def note(lender, field, path=None):
    """The row for this lender and field, or None when nobody has read it yet."""
    return next((r for r in load(path) if r["lender"] == lender and r["field"] == field), None)


def blank_days_late_is_repossessed(lender, path=None):
    """The lender's note when it says an empty days-late field (currentDelinquencyStatus) means the car was
    repossessed; otherwise None (the empty field stays unknown). AmeriCredit is the only one of our four lenders whose
    notes say so (Ex. 103 item 3(f)(25))."""
    r = note(lender, "currentDelinquencyStatus", path)
    return r if r and "repossessed" in (r["blank_means"] or "").lower() else None
