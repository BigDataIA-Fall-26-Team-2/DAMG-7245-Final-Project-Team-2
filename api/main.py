"""Read-only API over the pipeline's shared evidence records."""
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, computed_field

from contracts.evidence import EvidenceRecord
from .ask import router as ask_router
from .auth import require_session
from .dashboard import dashboard_router
from .filings import confirmed_at, router as filings_router
from .loan_tape import router as loan_tape_router
from .memos import memo_router
from .lantern import Snapshot, evidence_id, read_s3_snapshot, read_snapshot

Month = Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="Collection month (YYYY-MM).")]


class Evidence(EvidenceRecord):
    """All shared fields unchanged, plus identity, provenance and the shared verification predicate."""
    data_origin: Literal["lantern_parquet"] = "lantern_parquet"

    @computed_field
    @property
    def evidence_id(self) -> str:
        return evidence_id(self)

    @computed_field
    @property
    def is_verified(self) -> bool:
        return super().is_verified


class Trust(BaseModel):
    cik: str
    name: str
    periods: list[str]


class Freshness(BaseModel):
    status: Literal["fresh", "stale"]
    checked_at: datetime
    latest_period: str
    sec_confirmed_at: datetime | None = None


class Health(BaseModel):
    status: Literal["ok"]
    snapshot_id: str
    freshness: Freshness


class Measures(BaseModel):
    snapshot_id: str
    freshness: Freshness
    trust: Trust
    measures: list[Evidence]


def freshness(snapshot: Snapshot, latest_period: str, now: datetime | None = None) -> Freshness:
    # Stale after 24 hours without a check: the pipeline's evidence run, or the EDGAR watcher finding nothing new.
    confirmed = confirmed_at()
    last_check = max(snapshot.checked_at, confirmed) if confirmed else snapshot.checked_at
    age = ((now or datetime.now(timezone.utc)) - last_check).total_seconds()
    return Freshness(status="stale" if age > 86400 else "fresh", checked_at=snapshot.checked_at,
                     latest_period=latest_period, sec_confirmed_at=confirmed)


def configured_snapshot() -> Snapshot:
    directory = os.getenv("RTL_LANTERN_SNAPSHOT_DIR")
    s3 = os.getenv("RTL_LANTERN_SNAPSHOT_S3")
    if directory and s3:
        raise ValueError("Choose either RTL_LANTERN_SNAPSHOT_DIR or RTL_LANTERN_SNAPSHOT_S3")
    if s3:
        return read_s3_snapshot(s3)
    return read_snapshot(Path(directory or "data/curated/evidence"))


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        # Any missing, denied, corrupt or inconsistent publication fails startup. No demo fallback.
        snapshot = configured_snapshot()
        app.state.snapshot = snapshot
        app.state.snapshot_loaded_at = datetime.now(timezone.utc)
        app.state.evidence = {key: Evidence(**r.model_dump()) for key, r in snapshot.records.items()}
        trusts = {}
        for r in snapshot.records.values():
            trusts.setdefault(r.cik, {"name": r.trust, "periods": set()})["periods"].add(r.report_month)
        app.state.trusts = {cik: Trust(cik=cik, name=t["name"], periods=sorted(t["periods"]))
                            for cik, t in trusts.items()}
        app.state.ask_store = None
        if os.getenv("ANTHROPIC_API_KEY"):
            from agent.sql_store import SqlStore

            app.state.ask_store = SqlStore(list(snapshot.records.values()))
        try:
            yield
        finally:
            if app.state.ask_store is not None:
                app.state.ask_store.close()

    app = FastAPI(title="Read the Loans Evidence API", version="0.2.0", lifespan=lifespan,
                  description="Shared pipeline evidence from local Parquet or S3. Decimal values are strings.")

    @app.get("/health", response_model=Health, tags=["Service"])
    def health(request: Request):
        state = request.app.state
        latest = max(t.periods[-1] for t in state.trusts.values())
        return Health(status="ok", snapshot_id=state.snapshot.snapshot_id,
                      freshness=freshness(state.snapshot, latest))

    @app.get("/trusts", response_model=list[Trust], tags=["Trusts"], dependencies=[Depends(require_session)])
    def trusts(request: Request):
        return sorted(request.app.state.trusts.values(), key=lambda t: t.name)

    @app.get("/trusts/{cik}/measures", response_model=Measures, tags=["Trusts"], dependencies=[Depends(require_session)])
    def measures(cik: str, request: Request, period: Month = None):
        state = request.app.state
        trust = state.trusts.get(cik)
        if trust is None:
            raise HTTPException(404, "Unknown trust")
        if period is not None and period not in trust.periods:
            raise HTTPException(404, "No measures for that reporting period")
        return Measures(snapshot_id=state.snapshot.snapshot_id, freshness=freshness(state.snapshot, trust.periods[-1]),
                        trust=trust, measures=[r for r in state.evidence.values()
                                              if r.cik == cik and (period is None or r.report_month == period)])

    @app.get("/evidence/{evidence_id}", response_model=Evidence, tags=["Evidence"], dependencies=[Depends(require_session)])
    def evidence(evidence_id: str, request: Request):
        record = request.app.state.evidence.get(evidence_id)
        if record is None:
            raise HTTPException(404, "Evidence record not found")
        return record

    @app.get("/session", tags=["Service"])
    def session_info(session=Depends(require_session)):
        if session is None:
            raise HTTPException(503, "Hosted sign-in is not configured on the API")
        return {"role": session["role"]}

    app.include_router(filings_router)
    app.include_router(ask_router)
    app.include_router(dashboard_router())
    app.include_router(memo_router())
    app.include_router(loan_tape_router)
    return app


app = create_app()
