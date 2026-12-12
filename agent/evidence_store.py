"""Read-only evidence lookups behind the agent's get_measures, get_evidence and get_definition tools
(README 5.5 "Agentic workflow" table).

Every record is a contracts.evidence.EvidenceRecord, the shared record that pipeline/evidence.py
writes (PR #32). Records are keyed by cik:report_month:measure, and trusts are matched by CIK, not by
name. Definitions come from the records themselves (definition, formula, report_line, rules_version).
Real runs load the evidence Parquet with from_parquet(); tests build records in code.

The store serves every record it holds, with its status. Whether a record may support a verdict is
decided in verdict.py: only record.is_verified (status reconciled) does.
"""
import re
from pathlib import Path
from typing import get_args

from pydantic import BaseModel

from contracts import evidence as contract
from contracts.evidence import EvidenceRecord

from .schemas import PERIOD

MEASURES = get_args(contract.Measure)
SERIES = re.compile(r"\b(\d{4}-\d+)\b")       # a trust's series, e.g. 2019-1


def evidence_id(record: EvidenceRecord) -> str:
    """Stable ID for one value: trust CIK, collection month and measure identify it uniquely."""
    return f"{record.cik}:{record.report_month}:{record.measure}"


class Definition(BaseModel):
    """How one trust's measure is defined, as its evidence record states it."""
    cik: str
    measure: str
    unit: str
    definition: str
    formula: str
    report_line: str | None
    rules_version: str


class EvidenceStore:
    """Holds evidence records and answers exact lookups. It never computes a number."""

    def __init__(self, records: list[EvidenceRecord]):
        self._by_id: dict[str, EvidenceRecord] = {}
        for r in records:
            if r.measure not in MEASURES:
                raise ValueError(f"{r.measure} is not an approved measure")
            if not r.report_month:
                raise ValueError(f"record for {r.cik} {r.measure} has no report_month")
            key = evidence_id(r)
            if key in self._by_id:
                raise ValueError(f"duplicate evidence record {key}")
            self._by_id[key] = r

    @classmethod
    def from_parquet(cls, path: Path | str) -> "EvidenceStore":
        """The evidence Parquet written by pipeline/evidence.py (data/curated/evidence/evidence.parquet)."""
        return cls(contract.read_parquet(path))

    def trusts(self) -> dict[str, str]:
        """cik -> trust name, for every trust with evidence."""
        return {r.cik: r.trust or r.cik for r in self._by_id.values()}

    def periods(self, cik: str) -> list[str]:
        """Collection months with evidence for one trust, oldest first."""
        return sorted({r.report_month for r in self._by_id.values() if r.cik == cik})

    def get_measures(self, cik: str, measure: str, periods: list[str]) -> list[EvidenceRecord]:
        """Records for one trust and measure in the requested months. A month with no record is
        simply absent from the result; it never becomes zero."""
        if measure not in MEASURES:
            raise ValueError(f"{measure!r} is not an approved measure: {sorted(MEASURES)}")
        for p in periods:
            if not PERIOD.match(p):
                raise ValueError(f"{p!r} is not a YYYY-MM collection month")
        found = (self._by_id.get(f"{cik}:{p}:{measure}") for p in sorted(set(periods)))
        return [r for r in found if r is not None]

    def get_evidence(self, evidence_id_: str) -> EvidenceRecord | None:
        return self._by_id.get(evidence_id_)

    def get_definition(self, cik: str, measure: str) -> Definition | None:
        """The definition the trust's latest record of this measure carries."""
        records = [r for r in self._by_id.values() if r.cik == cik and r.measure == measure]
        if not records:
            return None
        r = max(records, key=lambda x: x.report_month)
        return Definition(cik=cik, measure=measure, unit=r.unit, definition=r.definition, formula=r.formula,
                          report_line=r.report_line, rules_version=r.rules_version)

    def find_cik(self, name: str | None) -> str | None:
        """The CIK of the one trust a name refers to, by lender and series ("CarMax 2019-1" matches
        "CarMax Auto Owner Trust 2019-1"). None when the name has no series, or matches no trust or
        more than one: a claim is never matched to a guessed trust."""
        if not name:
            return None
        series = SERIES.search(name)
        if not series:
            return None
        words = name.lower()
        hits = {r.cik for r in self._by_id.values()
                if r.trust and series.group(1) in r.trust
                and (r.lender or r.trust.split()[0]).lower().split()[0] in words}
        return hits.pop() if len(hits) == 1 else None
