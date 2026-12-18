"""Expose EDGAR watch status and coalesce authenticated on-demand checks."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from .auth import require_session

router = APIRouter(prefix="/filings")


def watch_dir():
    directory = os.getenv("RTL_EDGAR_WATCH_DIR")
    return Path(directory) if directory else None


def confirmed_at(now):
    """When the EDGAR watcher last found nothing on SEC missing from the published evidence, or None.

    None while the watcher is off, while a new publication waits for this API to reload it (reload-api marker),
    when watch.json has no readable time, or when that time is later than now. A missing or damaged file never
    fails a request."""
    directory = watch_dir()
    if directory is None or not (directory / "enabled").is_file() or (directory / "reload-api").exists():
        return None
    try:
        value = datetime.fromisoformat(json.loads((directory / "watch.json").read_text())["confirmed_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return value if value.tzinfo and value <= now else None


def freshness_status(checked_at, now):
    """Return "fresh" or "stale" and the watcher time that counted, for evidence the pipeline checked at checked_at.

    Stale after 24 hours without a check: the pipeline's validation or a clean EDGAR watcher cycle."""
    confirmed = confirmed_at(now)
    last_check = max(checked_at, confirmed) if confirmed else checked_at
    return "stale" if (now - last_check).total_seconds() > 86400 else "fresh", confirmed


@router.get("/updates")
def updates(request: Request, _session=Depends(require_session)):
    directory = watch_dir()
    if directory is None or not (directory / "enabled").is_file():
        return {"enabled": False, "events": []}
    snapshot = request.app.state.snapshot
    # A clean check changes freshness without a new snapshot, so an open dashboard takes it from this poll.
    status, confirmed = freshness_status(snapshot.checked_at, datetime.now(timezone.utc))
    freshness = {"status": status, "sec_confirmed_at": confirmed}
    try:
        state = json.loads((directory / "watch.json").read_text())
    except FileNotFoundError:
        return {"enabled": True, "events": [], "snapshot_id": snapshot.snapshot_id, "freshness": freshness}
    published = {}
    for record in snapshot.records.values():
        for accession in (record.report_accession, record.loan_accession):
            if accession:
                published[(record.cik, accession)] = record.report_month
    events = []
    for event in reversed(state["events"]):
        cik = event["trust_id"]
        trust = request.app.state.trusts.get(cik)
        accession = event["accession"]
        period = published.get((cik, accession))
        filing_url = None
        if cik.isdecimal() and re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession):
            filing_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm"
        events.append({**event, "trust_name": trust.name if trust else cik, "period": period, "filing_url": filing_url})
    return {
        "enabled": True, "snapshot_id": snapshot.snapshot_id, "checked_at": state["checked_at"], "events": events,
        "check_failed": bool(state["errors"] or state.get("consecutive_failures")), "publication_pending": state["pending"],
        "freshness": freshness,
    }


@router.post("/check", status_code=202)
def request_check(session=Depends(require_session)):
    if not session or session["role"] != "analyst":
        raise HTTPException(403, "Only analysts can request a filing check")
    directory = watch_dir()
    if directory is None or not (directory / "enabled").is_file():
        raise HTTPException(503, "On-demand filing checks are unavailable")
    # PathExists starts the same systemd service as the timer. One marker represents all pending clicks.
    (directory / "check-requested").touch(exist_ok=True)
    return {"queued": True}
