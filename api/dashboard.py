"""Project shared evidence for the dashboard and its versioned memo citations."""
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, HttpUrl

from contracts.evidence import Loans

from .auth import require_session

Status = Literal["reconciled", "not_reconciled", "unverified_inputs", "held", "no_comparable_evidence", "reported"]
Unit = Literal["loans", "USD", "percent"]
Measure = Literal["pool_balance", "late_count", "late_balance", "late_share_pct", "late_share_report_basis_pct"]

class Source(BaseModel):
    kind: Literal["servicer_report", "loan_file"]
    accession: str | None
    url: HttpUrl
    line: str | None = None


class Denominator(BaseModel):
    basis: Literal["loan_file_ending_balance", "servicer_reported_ending_balance"]
    value: Decimal = Field(description="Ending pool balance in USD used in this calculation.")
    source: Source | None
    source_description: str | None = None
    reconciliation_status: Literal["reconciled", "not_reconciled", "held"] | None = Field(
        description="Whether the loan-file pool balance agrees with the reported pool balance."
    )


class Result(BaseModel):
    evidence_id: str
    data_origin: Literal["saved_notebook_fixture", "lantern_parquet"] = Field(
        description="Provenance of the served values."
    )
    trust_id: str
    period: str
    measure: Measure
    unit: Unit
    reported_value: Decimal | None
    calculated_value: Decimal | None
    reason: str | None = None
    reason_code: str | None = None
    status: Status = Field(description="Reconciliation status for this specific calculation basis.")
    denominator: Denominator | None = Field(
        default=None, description="Pool balance used by this share. Null for counts and balances."
    )


class DashboardEvidence(Result):
    explanation: str | None = None
    report_excerpt: str | None = None
    definition: str
    calculation: str
    input_evidence_ids: list[str]
    sources: list[Source]
    report_share_basis: str | None = None
    late_groups: dict[str, Loans] | None = None
    rules_version: str | None = None


def dashboard_id(snapshot, record, measure):
    return f"{snapshot.snapshot_id}:{record.cik}:{record.report_month}:{measure}"


def project(snapshot, record):
    measure = "late_share_report_basis_pct" if record.measure == "late_share" else record.measure
    report = Source(kind="servicer_report", url=record.report_url, accession=record.report_accession,
                    line=record.report_line) if record.report_url else None
    loan = Source(kind="loan_file", url=record.loan_url,
                  accession=record.loan_accession) if record.loan_url else None
    late_groups = record.inputs.late_groups if record.measure in {"late_count", "late_balance"} else None
    if late_groups:
        total = sum(group.loans if record.measure == "late_count" else group.balance for group in late_groups.values())
        if total != record.computed_value:
            late_groups = None
    denominator = None
    if record.denominator_amount is not None:
        line = re.search(r"\bline (\d+)\b", record.denominator_source or "")
        denominator = Denominator(
            basis="servicer_reported_ending_balance", value=record.denominator_amount,
            source=report.model_copy(update={"line": line.group(1) if line else None}) if report else None,
            source_description=record.denominator_source, reconciliation_status=record.pool_check,
        )
    return DashboardEvidence(
        evidence_id=dashboard_id(snapshot, record, measure), data_origin="lantern_parquet",
        trust_id=record.cik, period=record.report_month, measure=measure,
        unit=record.unit, reported_value=record.reported_value, calculated_value=record.computed_value,
        status=record.status, reason=record.reason, reason_code=record.reason_code,
        explanation=record.explanation, report_excerpt=record.report_text, denominator=denominator,
        definition=record.definition, calculation=record.formula, report_share_basis=record.report_share_basis,
        late_groups=late_groups, rules_version=record.rules_version,
        input_evidence_ids=[dashboard_id(snapshot, record, "late_balance")] if measure == "late_share_report_basis_pct" else [],
        sources=[source for source in (report, loan) if source],
    )


def active_evidence(request, key):
    return snapshot_evidence(request.app.state.snapshot, key)


def snapshot_evidence(snapshot, key):
    """The dashboard record for a key of this snapshot, or None when the key is for another one."""
    run, _, shared_key = key.partition(":")
    if run != snapshot.snapshot_id:
        return None
    record = snapshot.records.get(shared_key.removesuffix(":late_share_report_basis_pct") + ":late_share"
                                  if shared_key.endswith(":late_share_report_basis_pct") else shared_key)
    if record is None:
        return None
    result = project(snapshot, record)
    return result if result.evidence_id == key else None


def report_html(record):
    source = next((s for s in record.sources if s.kind == "servicer_report"), None) if record else None
    accession = (source.accession or "").replace("-", "") if source else ""
    if not source or not re.fullmatch(r"[0-9]{18}", accession) or not record.trust_id.isdecimal():
        raise HTTPException(404, "No archived report preview for this filing")
    root = Path(os.getenv("RTL_SEC_ARCHIVE_DIR", "data/raw"))
    paths = [
        root / record.trust_id / accession / "ex991.htm",
        root / record.trust_id / f"{accession[:10]}-{accession[10:12]}-{accession[12:]}" / "ex991.htm",
    ]
    exhibit = next((path for path in paths if path.is_file()), None)
    bucket = os.getenv("RTL_REPORT_CACHE_BUCKET")
    if exhibit:
        html = exhibit.read_text(encoding="utf-8", errors="replace")
    elif bucket:
        from api.filing_cache import PreviewUnavailable, load_report

        try:
            html = load_report(bucket, record.trust_id, accession, str(source.url))
        except PreviewUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
    else:
        raise HTTPException(404, "No archived report preview for this filing")
    if "<TEXT>" in html:
        html = html.partition("<TEXT>")[2].partition("</TEXT>")[0]
    if not html.strip():
        raise HTTPException(404, "Archived filing preview is unavailable")
    return html, source


def dashboard_router():
    from .memos import archived_evidence

    router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

    def dashboard_evidence(request, key):
        saved = archived_evidence(key)
        if saved is not None:
            return DashboardEvidence.model_validate(saved)
        return active_evidence(request, key)

    @router.get("/trusts")
    def trusts(request: Request, _session=Depends(require_session)):
        return [{"trust_id": t.cik, "name": t.name, "periods": t.periods}
                for t in sorted(request.app.state.trusts.values(), key=lambda t: t.name)]

    @router.get("/trusts/{cik}/measures")
    def measures(cik: str, request: Request, _session=Depends(require_session)):
        from .main import freshness

        state = request.app.state
        trust = state.trusts.get(cik)
        if trust is None:
            raise HTTPException(404, "Unknown trust")
        return {
            "snapshot_id": state.snapshot.snapshot_id,
            "freshness": freshness(state.snapshot, trust.periods[-1]),
            "published_at": state.snapshot.published_at,
            "loaded_at": state.snapshot_loaded_at,
            "measures": [project(state.snapshot, r) for r in state.snapshot.records.values() if r.cik == cik],
        }

    @router.get("/evidence/{evidence_id}", response_model=DashboardEvidence)
    def evidence(evidence_id: str, request: Request, _session=Depends(require_session)):
        record = dashboard_evidence(request, evidence_id)
        if record is None:
            raise HTTPException(404, "Evidence record not found")
        return record

    @router.get("/trusts/{cik}/americredit-report-share")
    def americredit_report_share(cik: str, period: str, request: Request, _session=Depends(require_session)):
        from pipeline.americredit import report_basis_share

        snapshot = request.app.state.snapshot
        record = snapshot.records.get(f"{cik}:{period}:late_share")
        if record is None or record.lender != "AmeriCredit":
            raise HTTPException(404, "No AmeriCredit report measure for that trust and month")
        html, source = report_html(project(snapshot, record))
        try:
            result = report_basis_share(html)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if result["reported_pct"] != record.reported_value or result["ending_balance"] != record.denominator_amount:
            raise HTTPException(409, "This filing does not match the values in the active publication")
        return jsonable_encoder({
            "period": period, "source": source, "ending_share": record.computed_value,
            "ending_status": record.status, "ending_reason": record.reason, **result,
        }, custom_encoder={Decimal: str})

    @router.get("/evidence/{evidence_id}/report-preview", response_class=Response, tags=["Evidence"])
    def report_preview(evidence_id: str, request: Request, _session=Depends(require_session)):
        record = dashboard_evidence(request, evidence_id)
        html, _ = report_html(record)
        return Response(html, media_type="text/plain", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    return router
