"""Read-only evidence lookups behind the agent's get_measures, get_evidence and get_definition tools
(README 5.5 "Agentic workflow" table).

Every record is a validation.evidence.EvidenceRecord, the shared M1 contract. This file is the one
place that converts other evidence formats into that contract: today the CarMax sample through
validation.demo.build_records; later Guna's evidence Parquet (#32) or Lokesh's evidence API (#33)
get a loader here, and nothing else in agent/ changes.

Only the three approved measures (validation.definitions.DEFINITIONS) are served.
"""
import json
from pathlib import Path

from validation.definitions import DEFINITIONS, MeasureDefinition
from validation.demo import SAMPLE, build_records
from validation.evidence import EvidenceRecord

from .schemas import PERIOD


def evidence_id(record: EvidenceRecord) -> str:
    """Stable ID for one value: trust, collection month and measure identify it uniquely."""
    return f"{record.trust_id}:{record.period}:{record.measure}"


class EvidenceStore:
    """Holds published evidence records and answers exact lookups. It never computes a number."""

    def __init__(self, records: list[EvidenceRecord]):
        self._by_id: dict[str, EvidenceRecord] = {}
        for r in records:
            if r.measure not in DEFINITIONS:
                raise ValueError(f"{r.measure} is not an approved measure")
            key = evidence_id(r)
            if key in self._by_id:
                raise ValueError(f"duplicate evidence record {key}")
            self._by_id[key] = r

    @classmethod
    def from_carmax_sample(cls, path: Path = SAMPLE) -> "EvidenceStore":
        """CarMax 2019-1, June and July 2022, from Dhruvi's hand-recorded certificate values."""
        return cls(build_records(json.loads(path.read_text())))

    def trusts(self) -> dict[str, str]:
        """trust_id -> trust name, for every trust with evidence."""
        return {r.trust_id: r.trust_name for r in self._by_id.values()}

    def periods(self, trust_id: str) -> list[str]:
        """Collection months with evidence for one trust, oldest first."""
        return sorted({r.period for r in self._by_id.values() if r.trust_id == trust_id})

    def get_measures(self, trust_id: str, measure: str, periods: list[str]) -> list[EvidenceRecord]:
        """Records for one trust and measure in the requested months. A month with no record is
        simply absent from the result; it never becomes zero."""
        if measure not in DEFINITIONS:
            raise ValueError(f"{measure!r} is not an approved measure: {sorted(DEFINITIONS)}")
        for p in periods:
            if not PERIOD.match(p):
                raise ValueError(f"{p!r} is not a YYYY-MM collection month")
        found = (self._by_id.get(f"{trust_id}:{p}:{measure}") for p in sorted(set(periods)))
        return [r for r in found if r is not None]

    def get_evidence(self, evidence_id_: str) -> EvidenceRecord | None:
        return self._by_id.get(evidence_id_)

    def get_definition(self, trust_id: str, measure: str) -> MeasureDefinition | None:
        """The reviewed definition of a measure, for a trust we hold evidence for."""
        if trust_id not in self.trusts():
            return None
        return DEFINITIONS.get(measure)
