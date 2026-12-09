"""Read servicer certificates (EX-99.1) without an LLM.

Two lender-agnostic tools:
  1. numbers(): every number printed in the certificate. Reconciliation searches this set for our
     loan-file totals, so it needs no per-lender layout knowledge.
  2. labeled(): a few headline ratios (cumulative net loss %, 60+ delinquency %) found by label patterns.
     Patterns cover the wording of the lenders we have read; anything not found is left empty, never guessed.
"""
import html
import re

NUM_RE = re.compile(r"(?<![\d.])\(?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?|(?<![\d.,])\d+\.\d+(?![\d])|(?<![\d.,])\d{1,9}(?![\d.,])")


def to_text(raw: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    return re.sub(r"\s+", " ", t)


def number_spans(text: str):
    """Every number printed in the certificate with its position: [(value, start, end), ...]."""
    out = []
    for m in NUM_RE.finditer(text):
        s = m.group(0).strip("()").replace(",", "")
        try:
            out.append((float(s), m.start(), m.end()))
        except ValueError:
            pass
    return out


def numbers(text: str):
    return [v for v, _, _ in number_spans(text)]


_PCT = r"\(?(-?\d{1,3}(?:\.\d+)?)\s*%"

CNL_PATTERNS = [
    # "Cumulative Net Loss as a % of Initial Pool Balance 0.28 %" (Hyundai, World Omni)
    r"cumulative net loss(?:es)? as a % of[^%\d]{0,80}?" + _PCT,
    # "Cumulative Losses (net of recoveries) as a % of Initial Pool Balance 0.127%" (Fifth Third)
    r"cumulative losses \(net of recoveries\) as a % of[^%\d]{0,80}?" + _PCT,
    r"cumulative net loss(?:es)?\s*(?:ratio|percentage|%|as a percent(?:age)? of[^%]{0,80}?)[^%]{0,160}?" + _PCT,
    r"cumulative net loss(?:es)?[^%]{0,200}?" + _PCT,
    r"cumulative net (?:credit )?loss(?:es)?[^%]{0,200}?" + _PCT,
]

DQ60_PATTERNS = [
    r"60[\s-]*(?:\+|day|days|or more)[^%]{0,160}?delinquen[^%]{0,160}?" + _PCT,
    r"delinquency percentage[^%]{0,160}?" + _PCT,
    r"delinquency ratio[^%]{0,160}?" + _PCT,
]


def _first_pct(text, patterns):
    for p in patterns:
        for m in re.finditer(p, text, re.I):
            v = float(m.group(1))
            if 0 <= v < 100:
                return v, p
    return None, None


def _row_pcts(text, label):
    """For certificates laid out as '{n} Label {n} prev % current %': the % values in that row."""
    m = re.search(label + r"\s*\{\d+\}([^{]*)", text, re.I)
    return [float(v) for v in re.findall(r"(-?\d{1,3}(?:\.\d+)?)\s*%", m.group(1))] if m else []


def _row_last_pct(text, label):
    v = _row_pcts(text, label)
    return v[-1] if v else None


def _row_max_pct(text, label):
    # A cumulative loss can only grow. In a trust's final report the "current" column drops to 0.000% once the
    # pool is paid off, while the "previous" column still shows the real final figure, so take the larger one.
    v = _row_pcts(text, label)
    return max(v) if v else None


# Lender-specific rules, tried first. Each was written from a real certificate (see tests/fixtures and the report).
SPECIFIC_CNL = [
    ("ally_cumulative_table", lambda t: _m(r"cumulative loss rate.{0,300}?totals\s+[\d,\.]+\s+[\d,\.]+\s+(\d+\.\d+)\s*%", t)),
    ("americredit_realized_loss_pct", lambda t: _row_max_pct(t, r"aggregate realized loss percentage")),
]
SPECIFIC_DQ = [
    ("ally_accounts_over_60", lambda t: _m(r"accounts over 60 percent delinquent current\s+[\d,\.]+\s+\d+\s+[\d,\.]+\s+[\d,\.]+\s+[\d\.]+\s*%\s+[\d,]+\s+\d+\s+(\d+\.\d+)\s*%", t)),
    ("americredit_61_plus", lambda t: _row_last_pct(t, r"receivables with scheduled payment delinquent 61 days or more")),
]


def _m(p, t):
    m = re.search(p, t, re.I)
    return float(m.group(1)) if m else None


def labeled(text: str):
    cnl = dq = None
    cnl_p = dq_p = None
    for name, fn in SPECIFIC_CNL:
        v = fn(text)
        if v is not None and 0 <= v < 100:
            cnl, cnl_p = v, name
            break
    for name, fn in SPECIFIC_DQ:
        v = fn(text)
        if v is not None and 0 <= v < 100:
            dq, dq_p = v, name
            break
    if cnl is None:
        cnl, cnl_p = _first_pct(text, CNL_PATTERNS)
    if dq is None:
        dq, dq_p = _first_pct(text, DQ60_PATTERNS)
    return {"cnl_pct": cnl, "cnl_rule": cnl_p, "dq60_pct": dq, "dq60_rule": dq_p}
