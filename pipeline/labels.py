"""Labeled-field reading of servicer certificates for the cohort lenders.

For each lender and each reconciled total we name the exact certificate line (label) the number must come from.
Reconciliation then compares our loan-file total with THAT number only, instead of searching the whole document.
Each rule was written from real certificates (see tests/fixtures and docs/definitions.md) and is applied to text
produced by certs.to_text (whitespace collapsed).

A rule returns the labeled value or None (label not present in that month's layout). Notes record where a lender's
line is not the same concept as our loan-file total; those differences are shown to the reviewer.
"""
import re

# A dash printed instead of a number means zero (Santander prints an em dash, which can arrive as U+FFFD).
DASHES = ("–", "—", "�", "-")
MONEY = r"\$?\s?\(?([\d,]+(?:\.\d{2})?|[–—�-])\)?"
N = r"\{\d+\}"          # Santander/AmeriCredit line numbers, e.g. {8}
CNT = r"(?:[\d,]+|[–—�-])"


def _lender(trust: str):
    t = (trust or "").lower()
    for key, name in (("santander drive", "Santander Drive"), ("americredit", "AmeriCredit"),
                      ("ally auto", "Ally"), ("carmax", "CarMax")):
        if key in t:
            return name
    return None


RULES = {
    "Santander Drive": {
        "end_balance":   (rf"End of period aggregate Principal Balance {N} {MONEY}", 1),
        "begin_balance": (rf"Beginning of period aggregate Principal Balance {N} {MONEY}", 1),
        "dq31_60":       (rf"Delinquent {N} 31-60 days {N} {CNT} {MONEY}", 1),
        "dq61_90":       (rf"\b61-90 days {N} {CNT} {MONEY}", 1),
        "dq91_120":      (rf"\b91-120 days {N} {CNT} {MONEY}", 1),
        "charged_off":   (rf"Defaulted Receivables {N} {MONEY}", 1),
    },
    "AmeriCredit": {
        "end_balance":   (rf"End of period Aggregate Principal Balance {N} {MONEY}", 1),
        "begin_balance": (rf"Beginning of period Aggregate Principal Balance {N} {MONEY}", 1),
        "dq31_60":       (rf"\b31-60 days {N} {CNT} {MONEY}", 1),
        "dq61_90":       (rf"\b61-90 days {N} {CNT} {MONEY}", 1),
        "dq91_120":      (rf"\b91-120 days {N} {CNT} {MONEY}", 1),
        "charged_off":   (rf"Receivables becoming Liquidated Receivables during period {N} {MONEY}", 1),
    },
    "Ally": {
        # table row: Original | Beginning | Ending
        "end_balance":   (rf"Aggregate Receivables Principal Balance {MONEY} {MONEY} {MONEY}", 3),
        "begin_balance": (rf"Aggregate Receivables Principal Balance {MONEY} {MONEY} {MONEY}", 2),
        "dq31_60":       (rf"\b31 - 60 days {CNT} {MONEY}", 1),
        "dq61_90":       (rf"\b61 - 90 days {CNT} {MONEY}", 1),
        "dq91_120":      (rf"\b91 - 120 days {CNT} {MONEY}", 1),
        # Ally prints no gross charge-off line; the current-period "Net Charge-Offs" column is the closest line
        "charged_off":   (rf"Percent Delinquent Current {MONEY} {CNT} {MONEY}", 2),
    },
    "CarMax": {
        "end_balance":   (rf"Pool Balance on the close of the last day of the related Collection Period {MONEY}", 1),
        "begin_balance": (rf"Pool Balance on the close of the last day of the preceding Collection Period {MONEY}", 1),
        "dq31_60":       (rf"31 to 60 days past due {CNT} {MONEY}", 1),
        "dq61_90":       (rf"61 to 90 days past due {CNT} {MONEY}", 1),
        "dq91_120":      (rf"91 to 120 days past due {CNT} {MONEY}", 1),
        "charged_off":   (rf"\d\. Defaulted Receivables {MONEY}", 1),
    },
}

NOTES = {
    ("Ally", "charged_off"): "Ally's certificate calls this line 'Net Charge-Offs - Current'. Ally's Exhibit 103 states "
                             "that loan-file charged-off principal sums to this line (docs/definitions.md).",
    ("Ally", "end_balance"): "Ally's Exhibit 103: loan-file ending balances, excluding loans with a zero-balance date, "
                             "sum to 'Aggregate Receivables Face Amount - Ending Balance'.",
    ("AmeriCredit", "charged_off"): "Different concept: AmeriCredit's Exhibit 103 says a receivable can be 'liquidated' "
                                    "under the deal documents without being charged off, and small end-of-term "
                                    "write-offs are not reported as charge-offs.",
    ("Santander Drive", "charged_off"): "Certificate line is 'Defaulted Receivables'; not defined as equal to loan-file "
                                        "charged-off principal (differs in some months).",
}


def read(trust: str, item: str, text: str):
    """Return (value, label_text) for a lender's labeled line, or (None, None)."""
    rule = RULES.get(_lender(trust), {}).get(item)
    if not rule:
        return None, None
    pattern, group = rule
    m = re.search(pattern, text, re.I)
    if not m:
        return None, None
    raw = m.group(group).replace(",", "")
    if raw in DASHES:
        return 0.0, m.group(0)[:160]
    try:
        return float(raw), m.group(0)[:160]
    except ValueError:
        return None, None


def has_rules(trust: str) -> bool:
    return _lender(trust) in RULES
