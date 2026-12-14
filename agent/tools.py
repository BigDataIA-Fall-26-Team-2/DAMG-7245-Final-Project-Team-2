"""The claim agent's read-only tools: get_measures, get_evidence, get_definition (README 5.5).

Each tool reads the EvidenceStore and returns plain JSON-ready data. Arguments come from the model,
so every one is checked here; a bad call returns an error for the model instead of raising. A value
is shown only for a verified record (status reconciled): held, not reconciled and report-only values
are never handed to the model. run_guarded_sql comes from #15 later.
"""
from decimal import Decimal

from .evidence_store import MEASURES, EvidenceStore, evidence_id
from .prompts import TOOLS, ToolCall
from .schemas import PERIOD

MAX_MONTHS = 13


def _s(v):
    return str(v) if isinstance(v, Decimal) else v


def _error(message: str) -> dict:
    return {"error": message}


def get_measures(store: EvidenceStore, cik: str | None, measure: str | None, months: list[str] | None) -> dict:
    if not cik or measure not in MEASURES or not months:
        return _error(f"get_measures needs cik, one measure of {', '.join(MEASURES)}, and months")
    if len(months) > MAX_MONTHS or not all(isinstance(m, str) and PERIOD.match(m) for m in months):
        return _error(f"months must be 1 to {MAX_MONTHS} YYYY-MM strings")
    found = {r.report_month: r for r in store.get_measures(cik, measure, months)}
    rows = []
    for m in sorted(set(months)):
        r = found.get(m)
        if r is None:
            rows.append({"month": m, "status": "no record"})
            continue
        row = {"month": m, "status": r.status, "evidence_id": evidence_id(r), "unit": r.unit}
        if r.is_verified:
            row["value"] = _s(r.reported_value)
        rows.append(row)
    return {"cik": cik, "trust": store.trusts().get(cik), "measure": measure, "months": rows}


def get_evidence(store: EvidenceStore, evidence_id_: str | None) -> dict:
    r = store.get_evidence(evidence_id_ or "")
    if r is None:
        return _error(f"no evidence record {evidence_id_!r}")
    out = {"evidence_id": evidence_id_, "measure": r.measure, "month": r.report_month, "unit": r.unit,
           "status": r.status, "reason": r.reason, "formula": r.formula, "report_line": r.report_line,
           "report_url": r.report_url}
    if r.is_verified:
        out["value"] = _s(r.reported_value)
        out["inputs"] = {k: _s(v) for k, v in r.inputs.model_dump(exclude_none=True, mode="python").items()
                         if not isinstance(v, dict)}
    return out


def get_definition(store: EvidenceStore, cik: str | None, measure: str | None) -> dict:
    if not cik or measure not in MEASURES:
        return _error(f"get_definition needs cik and one measure of {', '.join(MEASURES)}")
    d = store.get_definition(cik, measure)
    return d.model_dump() if d else _error(f"no definition for {measure} of trust {cik}")


def run(call: ToolCall, store: EvidenceStore) -> tuple[str, dict]:
    """(tool name for the result tag, result). An unknown tool is refused, never guessed."""
    if call.tool == "get_measures":
        return call.tool, get_measures(store, call.cik, call.measure, call.months)
    if call.tool == "get_evidence":
        return call.tool, get_evidence(store, call.evidence_id)
    if call.tool == "get_definition":
        return call.tool, get_definition(store, call.cik, call.measure)
    return "unknown", _error(f"unknown tool; the tools are {', '.join(TOOLS)}")
