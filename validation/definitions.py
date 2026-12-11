"""The three approved measures (README 5.4, validation spec). One definition each.

A loan counts as late when it still owes money and is more than 30 days past due.
These match CarMax 2019-1 servicer certificate line 74 (74a-e buckets, 74f share).
"""
from pydantic import BaseModel, Field


class MeasureDefinition(BaseModel):
    name: str
    unit: str = Field(description="count, USD or percent")
    days_late_threshold: int = 30          # late means days past due > 30
    numerator: str
    denominator: str | None = None
    period_basis: str = "end of collection period"
    report_line: str                        # CarMax certificate line it is compared with
    printed_decimals: int                   # precision the report prints
    version: str = "rules-v1"


LATE_COUNT = MeasureDefinition(
    name="late_count", unit="count",
    numerator="number of loans with ending balance > 0 and days past due > 30",
    report_line="74a-e (number of receivables)", printed_decimals=0,
)
LATE_BALANCE = MeasureDefinition(
    name="late_balance", unit="USD",
    numerator="sum of ending balance of loans with ending balance > 0 and days past due > 30",
    report_line="74a-e (principal balance)", printed_decimals=2,
)
LATE_SHARE = MeasureDefinition(
    name="late_share", unit="percent",
    numerator="late_balance",
    denominator="ending pool balance (certificate line 5)",
    report_line="74f", printed_decimals=4,
)

DEFINITIONS = {d.name: d for d in (LATE_COUNT, LATE_BALANCE, LATE_SHARE)}
