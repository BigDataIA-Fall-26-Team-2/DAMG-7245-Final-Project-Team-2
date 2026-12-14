"""DEPRECATED: PR #31's first evidence record. Use contracts.evidence.EvidenceRecord in new code.

Kept only so code that still imports it keeps working while it migrates (PR #31 review). The demo and the tests
already use the shared record. Delete this file once `grep -rn "validation.evidence" --include=*.py .` finds
nothing.

Old name -> shared record (contracts/evidence.py): trust_id = cik, trust_name = trust, period = report_month,
definition_version = rules_version, filing_url = report_url. Unit "count" is now "loans".
"""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

Status = Literal["reconciled", "not_reconciled", "no_comparable_evidence", "held", "reported"]


class EvidenceRecord(BaseModel):
    trust_id: str
    trust_name: str
    period: str
    measure: str
    unit: str
    computed_value: Decimal | None
    reported_value: Decimal | None
    difference: Decimal | None
    formula: str
    inputs: dict[str, Decimal]
    report_line: str
    filing_url: str
    status: Status
    reason: str
    definition_version: str = "rules-v1"
