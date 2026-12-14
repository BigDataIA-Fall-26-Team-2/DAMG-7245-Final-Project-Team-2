"""Rules map a clear memo sentence to a StructuredClaim with no model call (README 5.5, Diagram 6).

Built from the notebook's section 5 rules (notebooks/memo_review_demo.ipynb), the dev part of the
labeled claim set and terms defined in the README. read() returns None whenever the sentence is
not clear to the rules: two directions, two values, an unknown measure. Such sentences go to the
model fallback, or count as insufficient evidence in the rules-only baseline. A wrong mapping is
worse than no mapping, so the rules stay conservative.
"""
import re
from decimal import Decimal

from pydantic import ValidationError

from .schemas import MemoContext, StructuredClaim

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
SHORT = ["Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sept", "Sep", "Oct", "Nov", "Dec"]
# Capitalized only, as memos write months, so the verb "may" is not read as May.
MONTH = re.compile(r"\b(" + "|".join([m.capitalize() for m in MONTHS] + SHORT) + r")\b\.?(?:\s+(\d{4}))?")
SINCE = re.compile(r"\b(?:since|from|after)\s+(?:the end of\s+)?$", re.I)   # "since June": June to the memo month
TRUST = re.compile(r"\b(CarMax|Santander(?: Drive)?|Ally|AmeriCredit)\b(?:\s+(?:Auto Owner Trust\s+)?(\d{4}-\d+))?", re.I)
# Days-late phrases. Each one is checked against the approved definition (more than 30 days past
# due) before it is removed, so its digits are not read as values. Approved: "more than / over /
# above / greater than 30 days", "30+ days", "31+ days", "at least 31 days". Anything else ("more
# than 60 days", "less than 30 days", "31-60 days", a plain "60 days") is a different population:
# no approved measure, so insufficient evidence (PR #35 review). Assumption: "30+ days past due" is
# read as the approved measure, as memos use "30+" for it; strictly, 30+ also includes day 30.
DAYS = re.compile(r"\b(?:(more than|greater than|over|above|at least|less than|fewer than|under|below)\s+)?"
                  r"(\d+)(\s*\+)?(?:\s*(?:-|–|to)\s*(\d+))?\s*days?\b", re.I)
# A direction word right after a negation: "did not increase", "didn't rise", "no increase",
# "has not risen". The claim is then that the measure did NOT move that way.
NEGATION = re.compile(r"(?:\b(?:not|never|no)|n't)\s+(?:\w+\s+)?$", re.I)
ANY_NEGATION = re.compile(r"\b(?:not|never|no|neither|nor)\b|n't\b", re.I)
# A bare year after "in/of/during/for" ("rose in 2022") is not a value; "rose to 2000" keeps its 2000.
YEAR = re.compile(r"\b(in|of|during|for)\s+(?:19|20)\d{2}\b(?![\d,]|\.\d|\s*%)", re.I)
NOT_DIRECTION = re.compile(r"\b(?:made|ended) up\b", re.I)   # "made up 5.98%", "ended up at 1,335": a level
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}
NUMBER = re.compile(r"(?P<usd>\$)?(?P<num>\d[\d,]*(?:\.\d+)?)"
                    r"(?:\s*(?P<scale>thousand|million|billion)\b|(?P<abbr>[KMB])\b)?"
                    r"(?P<pct>\s*(?:%|percent\b|percentage points?\b))?"
                    r"|\b(?P<word>" + "|".join(WORD_NUMBERS) + r")\b", re.I)
SCALE = {"thousand": 3, "k": 3, "million": 6, "m": 6, "billion": 9, "b": 9}
# "more than 1,300 loans": the number is a bound. Checked after days-late phrases are removed.
BOUND = re.compile(r"\b(no more than|at most|more than|over|above|at least|fewer than|less than|under|below)\s+"
                   r"(?=\$?\d|(?:" + "|".join(WORD_NUMBERS) + r")\b)", re.I)
BOUNDS = {"no more than": "at_most", "at most": "at_most", "more than": "above", "over": "above",
          "above": "above", "at least": "at_least", "fewer than": "below", "less than": "below",
          "under": "below", "below": "below"}
TO_LEVEL = re.compile(r"\b(?:to|at)\s+\$?\d", re.I)   # "rose to 1,335": the level reached, not the change

# README 5.6: predictions and investment advice are refused, never checked.
OUT_OF_SCOPE = re.compile(r"\b(will|forecast\w*|predict\w*|next (?:month|quarter|year)|buy|sell|invest\w*)\b", re.I)
# README 5.4 measures that are computed but not approved for verdicts yet (decision on PR #31 pending).
NOT_APPROVED = re.compile(r"\b(newly|became\b.*\blate|stopped being late|cured|charge.?offs?|loss(?:es)?)\b", re.I)
SHARE = re.compile(r"\b(share|rate)\b|\bof (?:the |its )?pool\b", re.I)
PERCENT = re.compile(r"%|\bpercent\w*", re.I)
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


def _month(m: re.Match, ctx: MemoContext) -> str:
    """YYYY-MM for a month name. With no year, the latest such month up to the memo month:
    in a January 2023 memo, "December" is 2022-12."""
    month = [x[:3] for x in MONTHS].index(m.group(1)[:3].lower()) + 1
    if m.group(2):
        return f"{m.group(2)}-{month:02d}"
    year, memo_month = map(int, ctx.period.split("-"))
    return f"{year - 1 if month > memo_month else year}-{month:02d}"


def _number(m: re.Match) -> Decimal:
    """The value of one NUMBER match, with million/thousand/billion applied."""
    if m.group("word"):
        return Decimal(WORD_NUMBERS[m.group("word").lower()])
    scale = (m.group("scale") or m.group("abbr") or "").lower()
    return Decimal(m.group("num").replace(",", "")).scaleb(SCALE.get(scale, 0))


def sentence_numbers(sentence: str) -> set[Decimal]:
    """Every number the sentence states, as written ("$14.0 million" -> 14000000). A model's claim
    may only use these: a number copied from a tool result is never accepted (README 5.6)."""
    return {_number(m) for m in NUMBER.finditer(sentence)}


def approved_days(m: re.Match) -> bool:
    """Whether one DAYS phrase means the approved population: more than 30 days past due."""
    qualifier, n, plus, upper = (m.group(1) or "").lower(), int(m.group(2)), m.group(3), m.group(4)
    if upper:                                         # a range such as 31-60 days: one aging bucket
        return False
    return ((qualifier in ("more than", "greater than", "over", "above") and n == 30)
            or (not qualifier and plus and n in (30, 31)) or (qualifier == "at least" and n == 31))


def unapproved_days(sentence: str) -> re.Match | None:
    """The first days-late phrase that is not the approved definition, if any."""
    return next((m for m in DAYS.finditer(sentence) if not approved_days(m)), None)


def is_memo_trust(name: str, ctx: MemoContext) -> bool:
    """A trust named in a sentence is the memo's trust when it names the memo's lender and either no
    series or the memo's series ("Santander's late share" in a Santander 2019-1 memo)."""
    t = TRUST.search(name or "")
    if not t:
        return False
    memo_series = re.search(r"\d{4}-\d+", ctx.trust)
    same_lender = t.group(1).split()[0].lower() == ctx.lender.split()[0].lower()
    return same_lender and t.group(2) in (None, memo_series and memo_series.group(0))


def read(sentence: str, ctx: MemoContext) -> StructuredClaim | None:
    try:
        return _read(sentence, ctx)
    except ValidationError:
        return None                              # e.g. "since July" in a July memo: no range to check


def _read(sentence: str, ctx: MemoContext) -> StructuredClaim | None:
    s = sentence
    quoted: list[str] = []

    def hit(pattern):
        m = pattern.search(s)
        if m:
            quoted.append(m.group(0))
        return m

    # Trust: the memo's trust (matched by CIK) unless the sentence names another one. Another trust
    # keeps its name and no CIK here; verdict.py looks its CIK up in the evidence, by lender and series.
    trust, cik = ctx.trust, ctx.cik
    t = TRUST.search(s)
    if t:
        if not is_memo_trust(t.group(0), ctx):
            trust, cik = f"{t.group(1)} {t.group(2) or ''}".strip(), None
        quoted.append(t.group(0))

    # Measure, checked from most to least specific.
    other_days = unapproved_days(s)
    if other_days:
        quoted.append(other_days.group(0))
    if other_days or hit(OUT_OF_SCOPE) or hit(NOT_APPROVED):
        return StructuredClaim(trust=trust, cik=cik, measure=None, kind="level", quoted_words=quoted, source="rules")
    if POOL.search(s) and not LATE.search(s):
        quoted.append(POOL.search(s).group(0))
        return StructuredClaim(trust=trust, cik=cik, measure=None, kind="level", quoted_words=quoted, source="rules")
    if not LATE.search(s):
        return None                              # every approved measure is about late loans
    # "of the pool" or "share" names the share. Otherwise a balance word wins over "%":
    # "the late balance rose 3%" is a 3% change in the balance, not the late share.
    if hit(SHARE):
        measure = "late_share"
    elif hit(BALANCE):
        measure = "late_balance"
    elif hit(PERCENT):
        measure = "late_share"
    elif hit(COUNT):
        measure = "late_count"
    else:
        hit(LATE)
        measure = "delinquency"

    # Months, then remove them, the trust series, days-late phrases and years, so their digits
    # are not read as values.
    found = list(MONTH.finditer(s))
    months = sorted({_month(m, ctx) for m in found})
    quoted += [m.group(0) for m in found]
    since = len(found) == 1 and SINCE.search(s[:found[0].start()])
    rest = YEAR.sub(r"\1 ", NOT_DIRECTION.sub(" ", DAYS.sub(" ", MONTH.sub(" ", TRUST.sub(" ", s)))))

    # A bound ("more than 1,300") is removed before the direction, so "more" there is not "up".
    bound = None
    b = BOUND.search(rest)
    if b:
        bound = BOUNDS[re.sub(r"\s+", " ", b.group(1).lower())]
        quoted.append(b.group(0).strip())
        rest = rest[:b.start()] + " " + rest[b.end():]

    # Direction ("more than 30 days" is removed first, so "more" there is not read as "up").
    up, down, flat = (p.search(rest) for p in (UP, DOWN, FLAT))
    if sum(bool(x) for x in (up, down, flat)) > 1:
        return None
    direction = "up" if up else "down" if down else "flat" if flat else None
    negated = False
    if direction:
        word = up or down or flat
        neg = NEGATION.search(rest[:word.start()])
        if neg:                                   # "did not increase": NOT up, never silently "up"
            negated = True
            quoted.append(neg.group(0).strip())
            rest = rest[:neg.start()] + " " + rest[neg.end():]
        quoted.append(word.group(0))
    if ANY_NEGATION.search(rest):
        return None                               # a "not" the rules cannot place: left to the model

    # Value and unit. Two values ("from 5.7598% to 5.9794%") are left to the model.
    values = list(NUMBER.finditer(rest))
    if len(values) > 1:
        return None
    value = unit = None
    to_level = False
    if values:
        v = values[0]
        quoted.append(v.group(0).strip())
        value = _number(v)
        if v.group("word"):
            unit = "loans"
        else:
            suffix = (v.group("pct") or "").lower()
            unit = ("USD" if v.group("usd") else "points" if "point" in suffix
                    else "percent" if suffix else "loans")
        if measure == "delinquency" or (unit == "loans" and measure != "late_count"):
            return None                          # a number without a clear measure or unit
        to_level = bool(TO_LEVEL.search(rest))
    if bound and value is None:
        return None
    if negated and value is not None:
        return None                               # "did not rise by 4": left to the model

    if direction:
        if len(months) > 2:
            return None
        if len(months) == 2:
            frm, to = months
        elif since:
            frm, to = months[0], ctx.period
        else:
            to = months[0] if months else ctx.period
            frm = _shift(to, -1)
        return StructuredClaim(trust=trust, cik=cik, measure=measure, kind="change", from_period=frm, to_period=to,
                               direction=direction, negated=negated, value=value, unit=unit, bound=bound,
                               change_value="new_level" if to_level else "size",
                               quoted_words=quoted, source="rules")
    if value is not None:
        if len(months) > 1:
            return None
        return StructuredClaim(trust=trust, cik=cik, measure=measure, kind="level",
                               period=months[0] if months else ctx.period, bound=bound,
                               value=value, unit=unit, quoted_words=quoted, source="rules")
    return None
