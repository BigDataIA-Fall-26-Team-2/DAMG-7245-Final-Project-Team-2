"""Check recent EDGAR submission metadata before running the publication pipeline."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import edgar, run, s3sync


FAILURES_BEFORE_ALERT = 3


def save(path, state):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        json.dump(state, output)
    os.replace(output.name, path)


def check(path, trusts):
    state = json.loads(path.read_text()) if path.exists() else {"seen": {}, "events": [], "pending": False}
    checked_at = datetime.now(timezone.utc).isoformat()
    errors = []
    for cik in trusts:
        try:
            recent = edgar.submissions(cik)["filings"]["recent"]
            filings = dict(zip(recent["accessionNumber"], recent["form"], strict=True))
        except Exception as error:
            errors.append(f"{cik}: {error}")
            continue
        current = {accession: form for accession, form in filings.items() if form in run.REPORT_AND_LOAN_FORMS}
        previous = state["seen"].get(cik)
        if previous is None:
            # Reconcile the first baseline without notifying on every historical filing.
            state["pending"] = True
        else:
            for accession in sorted(current.keys() - set(previous)):
                state["events"].append({
                    "trust_id": cik, "accession": accession, "form": current[accession], "detected_at": checked_at,
                })
                state["pending"] = True
        state["seen"][cik] = sorted(set(previous or ()) | current.keys())
    state["events"] = state["events"][-100:]
    state["checked_at"] = checked_at
    state["errors"] = errors
    save(path, state)
    return state


def main():
    folder = Path(os.environ["RTL_EDGAR_WATCH_DIR"])
    path = folder / "watch.json"
    if not run.COHORT.exists() and s3sync.target() is not None:
        s3sync.pull()
    trusts = run._cohort().cik.tolist()
    state = check(path, trusts)
    for error in state["errors"]:
        run.log.error("EDGAR watch: %s", error)
    failed = bool(state["errors"])
    if state["pending"] and len(state["errors"]) < len(trusts):
        # Recheck the full cohort and keep pending work until validation and publication succeed.
        failed = run.main(["daily"]) != 0
        if not failed:
            (folder / "reload-api").touch()
            state["pending"] = False

    if not failed and not state["pending"]:
        # Every trust answered and nothing on SEC is missing from the published evidence. The API counts this
        # time as a check, so quiet days without new filings do not turn the data stale.
        state["confirmed_at"] = state["checked_at"]
    failures = state.get("consecutive_failures", 0) + 1 if failed else 0
    state["consecutive_failures"] = failures
    save(path, state)
    if failed:
        run.log.error("EDGAR watcher failed %d consecutive checks", failures)
    # Trigger systemd's OnFailure once per incident. A successful cycle resets the count.
    return int(failures == FAILURES_BEFORE_ALERT)


if __name__ == "__main__":
    raise SystemExit(main())
