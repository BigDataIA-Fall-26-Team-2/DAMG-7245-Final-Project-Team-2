"""Reproduce the AmeriCredit servicer report's delinquency table."""
from decimal import Decimal, ROUND_HALF_UP
import re

from pipeline.certs import to_text

AMOUNT = r"[0-9][0-9,]*(?:\.[0-9]+)?"
LINE = r"\{([0-9]+)\}"
BUCKETS = ("31-60 days", "61-90 days", "91-120 days")


def amount(text):
    return Decimal(text.replace(",", ""))


def report_basis_share(html):
    text = to_text(html)
    beginning = re.search(
        rf"MONTHLY PERIOD RECEIVABLES PRINCIPAL BALANCE CALCULATION:\s*{LINE}\s*"
        rf"Beginning of period Aggregate Principal Balance\s*\{{\1\}}\s*\$?\s*({AMOUNT})", text, re.I
    )
    ending = re.search(rf"End of period Aggregate Principal Balance\s*{LINE}\s*\$?\s*({AMOUNT})", text, re.I)
    section = re.search(r"\bDELINQUENCY:\s*Receivables with Scheduled Payment delinquent\s+Units\s+Dollars\s+Percentage\s+(.*?)\s+ASSET REPRESENTATIONS REVIEW",
                        text, re.I)
    if not beginning or not ending or not section:
        raise ValueError("The required pool balances or delinquency table could not be identified.")
    table = section[1].strip()
    rows = []
    for label in (*BUCKETS, "Total"):
        pattern = rf"^{LINE}\s*{label}\s*\{{\1\}}\s*[0-9,]+\s*\$?\s*({AMOUNT})\s+([0-9]+\.[0-9]+)\s*%"
        match = re.match(pattern, table, re.I)
        if not match:
            raise ValueError(f"The filing does not have the expected {label} row.")
        line, balance, rate = match.groups()
        rows.append({"label": label, "line": line, "balance": amount(balance), "reported_pct": Decimal(rate)})
        table = table[match.end():].strip()
    if table:
        raise ValueError("Unexpected rows in the delinquency table.")
    denominator = amount(beginning[2])
    end_balance = amount(ending[2])
    buckets, total = rows[:-1], rows[-1]
    value = None
    if denominator > 0:
        for bucket in buckets:
            bucket["calculated_pct"] = (bucket["balance"] * 100 / denominator).quantize(
                bucket["reported_pct"], rounding=ROUND_HALF_UP
            )
        value = sum(bucket["calculated_pct"] for bucket in buckets)
    matched = value is not None and value == total["reported_pct"] and all(
        bucket["calculated_pct"] == bucket["reported_pct"] for bucket in buckets
    )
    return {
        "beginning_balance": denominator, "beginning_line": beginning[1],
        "ending_balance": end_balance, "ending_line": ending[1],
        "reported_pct": total["reported_pct"], "reported_line": total["line"],
        "calculated_pct": value, "buckets": buckets,
        "status": "matched_filing" if matched else "unavailable" if value is None else "does_not_match",
    }
