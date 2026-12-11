"""Rules map a clear memo sentence to a StructuredClaim with no model call (README 5.5, Diagram 6).

Built from the notebook's section 5 rules (notebooks/memo_review_demo.ipynb), the dev part of the
labeled claim set and terms defined in the README. read() returns None whenever the sentence is
not clear to the rules: two directions, two values, an unknown measure. Such sentences go to the
model fallback, or count as insufficient evidence in the rules-only baseline. A wrong mapping is
worse than no mapping, so the rules stay conservative.
"""
import re
from decimal import Decimal

from .schemas import MemoContext, StructuredClaim

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
# Capitalized only, as memos write months, so the verb "may" is not read as May.
MONTH = re.compile(r"\b(" + "|".join(m.capitalize() for m in MONTHS) + r")\b(?:\s+(\d{4}))?")
TRUST = re.compile(r"\b(CarMax|Santander(?: Drive)?|Ally|AmeriCredit)\b(?:\s+(?:Auto Owner Trust\s+)?(\d{4}-\d+))?", re.I)
DAYS = re.compile(r"\b(?:(?:more than|less than|at least|over)\s+)?\d+\s+(?:to\s+\d+\s+)?days?\b", re.I)
NOT_DIRECTION = re.compile(r"\bmade up\b", re.I)    # "late loans made up 5.98%" is a level, not a rise
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}
NUMBER = re.compile(r"(\$)?(\d[\d,]*(?:\.\d+)?)(\s*(?:%|percent\b|percentage points?\b))?"
                    r"|\b(" + "|".join(WORD_NUMBERS) + r")\b", re.I)

# README 5.6: predictions and investment advice are refused, never checked.
OUT_OF_SCOPE = re.compile(r"\b(will|forecast\w*|predict\w*|next (?:month|quarter|year)|buy|sell|invest\w*)\b", re.I)
# README 5.4 measures that are computed but not approved for verdicts yet (decision on PR #31 pending).
NOT_APPROVED = re.compile(r"\b(newly|became\b.*\blate|stopped being late|cured|charge.?offs?|loss(?:es)?)\b", re.I)
SHARE = re.compile(r"\b(share|rate|percent\w*)\b|%", re.I)
POOL = re.compile(r"\bpool balance\b", re.I)
LATE = re.compile(r"\b(late|overdue|delinquen\w*|past due)\b", re.I)
BALANCE = re.compile(r"\b(balances?|dollars?|owed?|amount)\b|\$", re.I)
COUNT = re.compile(r"\b(number of|count|how many|loans)\b", re.I)

UP = re.compile(r"\b(increas\w*|rose|rise[sn]?|rising|grew|grow\w*|higher|more|up|worsen\w*|climb\w*)\b", re.I)
DOWN = re.compile(r"\b(decreas\w*|fell|fall\w*|dropped|drops?|lower|less|fewer|down|declin\w*|shr[ai]nk\w*|improv\w*)\b", re.I)
FLAT = re.compile(r"\b(unchanged|stable|flat|steady|stayed the same)\b", re.I)


def _shift(period: str, months: int) -> str:
    y, m = map(int, period.split("-"))
    y, m = divmod(y * 12 + m - 1 + months, 12)
    return f"{y:04d}-{m + 1:02d}"


def read(sentence: str, ctx: MemoContext) -> StructuredClaim | None:
    s = sentence
    quoted: list[str] = []

    def hit(pattern):
        m = pattern.search(s)
        if m:
            quoted.append(m.group(0))
        return m

    # Trust: a named trust other than the memo's gets no evidence; otherwise the memo's trust.
    trust = ctx.trust
    t = TRUST.search(s)
    if t:
        named = f"{t.group(1)} {t.group(2) or ''}".strip()
        if not (t.group(1).lower() == "carmax" and t.group(2) in (None, ctx.trust.split()[-1])):
            trust = named
        quoted.append(t.group(0))

    # Measure, checked from most to least specific.
    if hit(OUT_OF_SCOPE) or hit(NOT_APPROVED):
        return StructuredClaim(trust=trust, measure=None, kind="level", quoted_words=quoted, source="rules")
    if POOL.search(s) and not LATE.search(s):
        quoted.append(POOL.search(s).group(0))
        return StructuredClaim(trust=trust, measure=None, kind="level", quoted_words=quoted, source="rules")
    if not LATE.search(s):
        return None                              # every approved measure is about late loans
    if hit(SHARE):
        measure = "late_share"
    elif hit(BALANCE):
        measure = "late_balance"
    elif hit(COUNT):
        measure = "late_count"
    else:
        hit(LATE)
        measure = "delinquency"

    # Months, then remove them, the trust series and "30 days" so their digits are not read as values.
    months = []
    for m in MONTH.finditer(s):
        year = m.group(2) or ctx.period[:4]
        months.append(f"{year}-{MONTHS.index(m.group(1).lower()) + 1:02d}")
        quoted.append(m.group(0))
    months = sorted(set(months))
    rest = NOT_DIRECTION.sub(" ", DAYS.sub(" ", MONTH.sub(" ", TRUST.sub(" ", s))))

    # Direction ("more than 30 days" is removed first, so "more" there is not read as "up").
    up, down, flat = (p.search(rest) for p in (UP, DOWN, FLAT))
    if sum(bool(x) for x in (up, down, flat)) > 1:
        return None
    direction = "up" if up else "down" if down else "flat" if flat else None
    if direction:
        quoted.append((up or down or flat).group(0))

    # Value and unit. Two values ("from 5.7598% to 5.9794%") are left to the model.
    values = list(NUMBER.finditer(rest))
    if len(values) > 1:
        return None
    value = unit = None
    if values:
        v = values[0]
        quoted.append(v.group(0).strip())
        if v.group(4):
            value, unit = Decimal(WORD_NUMBERS[v.group(4).lower()]), "count"
        else:
            value = Decimal(v.group(2).replace(",", ""))
            suffix = (v.group(3) or "").lower()
            unit = ("USD" if v.group(1) else "points" if "point" in suffix
                    else "percent" if suffix else "count")
        if measure == "delinquency" or (unit == "count" and measure != "late_count"):
            return None                          # a number without a clear measure or unit

    if direction:
        if len(months) > 2:
            return None
        if len(months) == 2:
            frm, to = months
        else:
            to = months[0] if months else ctx.period
            frm = _shift(to, -1)
        return StructuredClaim(trust=trust, measure=measure, kind="change", from_period=frm, to_period=to,
                               direction=direction, value=value, unit=unit, quoted_words=quoted, source="rules")
    if value is not None:
        if len(months) > 1:
            return None
        return StructuredClaim(trust=trust, measure=measure, kind="level",
                               period=months[0] if months else ctx.period,
                               value=value, unit=unit, quoted_words=quoted, source="rules")
    return None
