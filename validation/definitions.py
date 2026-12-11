"""The three approved measures, in words (docs/validation_spec.md rules-v2, README 5.4).

The calculation lives in one place only: pipeline/evidence.py (LATE, DEFINITIONS, FORMULAS). This file is the
reviewer's reference: what each number means, which CarMax report line it is checked against, and how many
decimals that line prints. tests/test_validation.py checks that this file and the pipeline say the same thing.

Late loan (rules-v2): still in the pool (no zero-balance code, so not paid off, charged off or bought back) and
more than 30 days past due at the end of the collection period. A late loan owing $0 is still counted; it adds $0
to the balance.
CarMax exception (spec 2.3): if a late loan in the pool owes less than $0, all three numbers for that month are
held (DEFINITION_UNRESOLVED) until the team settles the rule.

Example (Lokesh, PR #31 review): A owes $500, B owes $0, C owes $0 and has a zero-balance code, all 45 days late.
A and B are counted, C has left the pool: late count 2, late balance $500.
"""
from pydantic import BaseModel, Field

RULES_VERSION = "rules-v2"
LATE_RULE = ("still in the pool (no zero-balance code) and more than 30 days past due at the end of the "
             "collection period, including loans owing $0")
BELOW_ZERO_RULE = ("CarMax: a late loan in the pool owing less than $0 holds all three numbers for that month "
                   "(DEFINITION_UNRESOLVED, spec 2.3)")


class MeasureDefinition(BaseModel):
    name: str
    unit: str = Field(description="loans, USD or percent (same words as contracts.evidence.UNITS)")
    days_late_threshold: int = 30          # late means more than 30 days past due
    numerator: str
    denominator: str | None = None
    period_basis: str = "end of collection period"
    report_line: str                       # CarMax 2019-1 certificate line it is compared with
    printed_decimals: int                  # how many decimals that line prints
    version: str = RULES_VERSION


LATE_COUNT = MeasureDefinition(
    name="late_count", unit="loans",
    numerator=f"number of loans {LATE_RULE}",
    report_line="74e", printed_decimals=0,
)
LATE_BALANCE = MeasureDefinition(
    name="late_balance", unit="USD",
    numerator=f"sum of the end-of-period balance of loans {LATE_RULE}",
    report_line="74e", printed_decimals=2,
)
LATE_SHARE = MeasureDefinition(
    name="late_share", unit="percent",
    numerator="late_balance",
    denominator=("end-of-period pool balance printed in the servicer report (CarMax line 5), "
                 "not the loan file's own pool balance"),
    report_line="74f", printed_decimals=4,
)

DEFINITIONS = {d.name: d for d in (LATE_COUNT, LATE_BALANCE, LATE_SHARE)}
