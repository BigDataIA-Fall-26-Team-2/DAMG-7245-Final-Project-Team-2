"""Read-only evidence endpoints for the committed CarMax notebook snapshot."""
import json
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl

Month = Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="Collection month in YYYY-MM format. Omit to return all saved months.", openapi_examples={"july": {"summary": "July 2022", "value": "2022-07"}})]
Status = Literal["reconciled", "not_reconciled", "unverified_inputs"]
Unit = Literal["loans", "USD", "percent"]
Measure = Literal["pool_balance", "late_count", "late_balance", "late_share_pct", "late_share_report_basis_pct"]


class Source(BaseModel):
    kind: Literal["servicer_report", "loan_file"]
    accession: str
    url: HttpUrl
    line: str | None = None


class Denominator(BaseModel):
    basis: Literal["loan_file_ending_balance", "servicer_reported_ending_balance"]
    value: Decimal = Field(description="Ending pool balance in USD used in this calculation.")
    source: Source
    reconciliation_status: Literal["reconciled", "not_reconciled"] = Field(
        description="Whether the loan-file pool balance agrees with the reported pool balance."
    )


class Result(BaseModel):
    evidence_id: str
    data_origin: Literal["saved_notebook_fixture"] = Field(
        description="Provenance of the served values. This snapshot comes from saved notebook outputs."
    )
    trust_id: str
    period: str
    measure: Measure
    unit: Unit
    reported_value: Decimal
    calculated_value: Decimal
    status: Status = Field(description="Reconciliation status for this specific calculation basis.")
    denominator: Denominator | None = Field(
        default=None, description="Pool balance used by this share. Null for counts and balances."
    )


class Evidence(Result):
    definition: str
    calculation: str
    input_evidence_ids: list[str]
    sources: list[Source]


class Trust(BaseModel):
    trust_id: str
    name: str
    periods: list[str]


class Freshness(BaseModel):
    status: Literal["snapshot", "fresh", "stale"]
    published_at: datetime | None
    latest_period: str


class Health(BaseModel):
    status: Literal["ok"]
    snapshot_id: str
    freshness: Freshness


class Measures(BaseModel):
    snapshot_id: str
    freshness: Freshness
    trust: Trust
    measures: list[Result]


DEFINITIONS = {
    "pool_balance": ("USD", "Ending outstanding pool balance", "Sum ending loan balances", "5"),
    "late_count": ("loans", "Loans more than 30 days late with a positive ending balance", "Count qualifying loans", "74e"),
    "late_balance": ("USD", "Ending balance of loans more than 30 days late", "Sum ending balances of qualifying loans", "74e"),
    "late_share_pct": ("percent", "Late balance as a share of the loan-file ending balance", "Loan-file late balance divided by loan-file ending balance, multiplied by 100", "74f"),
    "late_share_report_basis_pct": ("percent", "Late balance as a share of the servicer-reported ending balance", "Loan-file late balance divided by servicer-reported ending balance, multiplied by 100", "74f"),
}
SNAPSHOT = json.loads((Path(__file__).parent / "fixtures" / "carmax.json").read_text())
TRUST = Trust(trust_id=SNAPSHOT["trust_id"], name=SNAPSHOT["trust_name"], periods=sorted(SNAPSHOT["months"]))


def freshness(published_at: datetime | None, now: datetime) -> Freshness:
    status = "snapshot" if published_at is None else (
        "stale" if (now - published_at).total_seconds() > 86400 else "fresh"
    )
    return Freshness(status=status, published_at=published_at, latest_period=TRUST.periods[-1])


def current_freshness() -> Freshness:
    from datetime import timezone

    stamp = SNAPSHOT["published_at"]
    return freshness(datetime.fromisoformat(stamp) if stamp else None, datetime.now(timezone.utc))


def evidence_id(period: str, measure: str) -> str:
    return f"{SNAPSHOT['snapshot_id']}:{TRUST.trust_id}:{period}:{measure}"


def build_evidence() -> dict[str, Evidence]:
    results = {}
    for period, month in SNAPSHOT["months"].items():
        prefix = f"https://www.sec.gov/Archives/edgar/data/{TRUST.trust_id}"
        cert = month["certificate_accession"]
        loan = month["loan_accession"]
        report_url = f"{prefix}/{cert}/{month['certificate_file']}"
        loan_source = Source(kind="loan_file", accession=loan, url=f"{prefix}/{loan}/cart20191.xml")
        reported_pool = Decimal(month["reported"]["pool_balance"])
        calculated_pool = Decimal(month["calculated"]["pool_balance"])
        pool_status = "reconciled" if reported_pool == calculated_pool else "not_reconciled"
        late_balance = Decimal(month["calculated"]["late_balance"])
        late_balance_matches = late_balance == Decimal(month["reported"]["late_balance"])
        for measure, (unit, definition, calculation, line) in DEFINITIONS.items():
            is_report_basis = measure == "late_share_report_basis_pct"
            is_share = is_report_basis or measure == "late_share_pct"
            reported = Decimal(month["reported"]["late_share_pct" if is_share else measure])
            denominator = None
            inputs = []
            if is_share:
                pool = reported_pool if is_report_basis else calculated_pool
                denominator = Denominator(
                    basis="servicer_reported_ending_balance" if is_report_basis else "loan_file_ending_balance",
                    value=pool,
                    source=Source(kind="servicer_report", accession=cert, url=report_url, line="5")
                    if is_report_basis else loan_source,
                    reconciliation_status=pool_status,
                )
                calculated = (late_balance / pool * 100).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                inputs = ["late_balance", "pool_balance"]
            else:
                calculated = Decimal(month["calculated"][measure])
            status = "reconciled" if reported == calculated else "not_reconciled"
            if is_share and (not late_balance_matches or (not is_report_basis and pool_status != "reconciled")):
                status = "unverified_inputs"
            key = evidence_id(period, measure)
            results[key] = Evidence(
                evidence_id=key, data_origin="saved_notebook_fixture",
                trust_id=TRUST.trust_id, period=period,
                measure=measure, unit=unit, reported_value=reported,
                calculated_value=calculated, status=status, denominator=denominator,
                definition=definition, calculation=calculation,
                input_evidence_ids=[evidence_id(period, m) for m in inputs],
                sources=[
                    Source(kind="servicer_report", accession=cert, url=report_url, line=line),
                    loan_source,
                ],
            )
    return results


EVIDENCE = build_evidence()
app = FastAPI(
    title="Read the Loans Evidence API",
    version="0.1.0",
    description=(
        "Read-only access to the saved CarMax June–July 2022 snapshot. "
        "Start with GET /trusts, list the measures for a trust, then copy a returned "
        "evidence ID into GET /evidence/{evidence_id}. Monetary values use decimal strings."
    ),
)


@app.get("/health", response_model=Health, tags=["Service"], summary="Check API health and snapshot freshness")
def health() -> Health:
    return Health(status="ok", snapshot_id=SNAPSHOT["snapshot_id"], freshness=current_freshness())


@app.get("/trusts", response_model=list[Trust], tags=["Trusts"], summary="List trusts and available collection months")
def list_trusts() -> list[Trust]:
    return [TRUST]


@app.get(
    "/trusts/{trust_id}/measures",
    response_model=Measures,
    tags=["Trusts"],
    summary="List measures and both late-balance share calculations",
    description=(
        "The loan-file share uses the ending balance from the loan file. "
        "The report-basis share uses the servicer’s reported ending balance. "
        "Both rows expose the denominator amount, source and pool reconciliation status."
    ),
    responses={404: {"description": "Trust or collection month not found"}},
)
def get_measures(trust_id: str, period: Month = None) -> Measures:
    if trust_id != TRUST.trust_id:
        raise HTTPException(404, "Unknown trust")
    if period is not None and period not in TRUST.periods:
        raise HTTPException(404, "No saved measures for that reporting period")
    return Measures(
        snapshot_id=SNAPSHOT["snapshot_id"], freshness=current_freshness(), trust=TRUST,
        measures=[value for value in EVIDENCE.values() if period is None or value.period == period],
    )


@app.get(
    "/evidence/{evidence_id}",
    response_model=Evidence,
    tags=["Evidence"],
    summary="Trace a measure to its calculation and SEC filings",
    responses={404: {"description": "Evidence record not found"}},
)
def get_evidence(evidence_id: str) -> Evidence:
    record = EVIDENCE.get(evidence_id)
    if record is None:
        raise HTTPException(404, "Evidence record not found")
    return record
