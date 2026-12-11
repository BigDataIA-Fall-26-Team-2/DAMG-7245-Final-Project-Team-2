"""Evidence record: the shared format every component reads (M1 contract)."""
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel

# reported: the filing's own value, not yet recomputed from the loan file
Status = Literal["reconciled", "not_reconciled", "no_comparable_evidence", "held", "reported"]


class EvidenceRecord(BaseModel):
    trust_id: str
    trust_name: str
    period: str                       # collection period, YYYY-MM
    measure: str                      # late_count | late_balance | late_share
    unit: str
    computed_value: Decimal | None    # from the loan file (None if held)
    reported_value: Decimal | None    # from the servicer certificate
    difference: Decimal | None        # computed - reported
    formula: str
    inputs: dict[str, Decimal]
    report_line: str
    filing_url: str
    status: Status
    reason: str
    definition_version: str = "rules-v1"
