"""Matching rule (validation spec section 4, README 5.7 stage 5).

count   : equal as whole numbers
USD     : equal to the cent, or within $2 only when the report prints whole
          dollars and the reported amount is at least $1,000
percent : equal at the filing's printed precision (4 decimals for CarMax)
Missing values never become zero.
"""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def compare(unit: str, computed, reported, *, printed_whole_dollars=False, printed_decimals=4):
    """Return (status, reason, difference)."""
    if reported is None:
        return "no_comparable_evidence", "No matching report line.", None
    if computed is None:
        return "held", "Inputs missing; value not calculated.", None
    computed, reported = Decimal(str(computed)), Decimal(str(reported))

    if unit == "count":
        diff = computed - reported
        ok = computed == computed.to_integral_value() and diff == 0
        return _result(ok, diff, "Equal as whole numbers.", "Count differs.")

    if unit == "USD":
        diff = computed.quantize(CENT) - reported.quantize(CENT)
        if diff == 0:
            return "reconciled", "Equal to the cent.", diff
        if printed_whole_dollars and abs(reported) >= 1000 and abs(diff) <= 2:
            return "reconciled", "Within $2 of a whole-dollar report line.", diff
        return "not_reconciled", "Differs from the report line.", diff

    if unit == "percent":
        q = Decimal(1).scaleb(-printed_decimals)
        rounded = computed.quantize(q, rounding=ROUND_HALF_UP)
        diff = rounded - reported.quantize(q)
        return _result(diff == 0, diff, f"Equal at {printed_decimals} decimals.",
                       f"Differs at {printed_decimals} decimals.")

    raise ValueError(f"Unknown unit: {unit}")


def _result(ok, diff, ok_reason, bad_reason):
    return ("reconciled", ok_reason, diff) if ok else ("not_reconciled", bad_reason, diff)
