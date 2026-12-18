"""Check recent EDGAR submission metadata before running the publication pipeline."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import edgar, run, s3sync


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
    if not state["pending"] or len(state["errors"]) == len(trusts):
        return int(bool(state["errors"]))
    # A partial scan can still detect amendments. Daily rechecks every trust
    # and only publishes a complete validated cohort. Keep pending on failure.
    result = run.main(["daily"])
    if result == 0:
        (folder / "reload-api").touch()
        state["pending"] = False
        save(path, state)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
