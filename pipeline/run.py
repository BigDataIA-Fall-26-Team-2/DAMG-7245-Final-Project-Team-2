"""Command-line runner (the same steps the Airflow DAG calls).

  python -m pipeline.run trusts          # search SEC again for car-loan trusts (only when asked; not part of all)
  python -m pipeline.run cohort          # pick the cohort trusts
  python -m pipeline.run plan            # build month-by-month plans for cohort trusts
  python -m pipeline.run ingest          # download + parse + reconcile every cohort trust-month
  python -m pipeline.run loss-plan       # plans (month 6 + last month only) for all finished trusts
  python -m pipeline.run loss-ingest     # certificates for those months
  python -m pipeline.run collect         # write gold tables (reconciliation, certificates)
  python -m pipeline.run all             # everything above in order
  python -m pipeline.run replan          # plan the cohort again from SEC's list; show months whose files change
  python -m pipeline.run refresh         # download what replan changed; then pipeline.rebuild, pipeline.evidence
"""
import datetime as dt
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

from . import config, discover, ingest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    handlers=[logging.FileHandler(config.STATE / "run.log", encoding="utf-8"), logging.StreamHandler(sys.stdout)])
log = logging.getLogger("run")
COHORT = config.STATE / "cohort.csv"


def step_trusts():
    """Search SEC again and show how the answer differs from the reference list. The reference list changes only
    when a person replaces it, because it decides which trusts the cohort and the loss test use."""
    found = discover.find_trusts()
    out = config.STATE / "trusts_found.csv"
    found.to_csv(out, index=False)
    ref, new = set(discover.load_trusts().cik), set(found.cik.str.lstrip("0"))
    log.info("%d car-loan trusts found, written to %s; reference list has %d. Not in the reference list: %s. "
             "In the reference list but not found: %s", len(new), out, len(ref), sorted(new - ref), sorted(ref - new))


def step_cohort():
    c = discover.select_cohort()
    c.to_csv(COHORT, index=False)
    log.info("cohort: %d trusts\n%s", len(c), c.to_string(index=False))
    return c


def _cohort():
    return pd.read_csv(COHORT, dtype={"cik": str}) if COHORT.exists() else step_cohort()


def step_plan():
    for cik in _cohort().cik:
        if discover.load_plan(cik):
            continue
        try:
            rows = discover.plan_trust(cik)
        except Exception as e:
            log.error("plan %s failed: %s (will retry on next run)", cik, e)
            continue
        discover.save_plan(cik, rows)
        log.info("plan %s: %d months, %d with loan file, %d with certificate", cik, len(rows),
                 sum(bool(r["loan_url"]) for r in rows), sum(bool(r["cert_url"]) for r in rows))


def _run_months(months, with_loans, workers):
    ok = fail = 0
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(ingest.ingest_month, m, with_loans): m for m in months}
        for f in as_completed(futs):
            m = futs[f]
            try:
                r = f.result()
                ok += 1
                if with_loans:
                    log.info("ok %s seq %s passed=%s %s", m["cik"], m["seq"], r.get("passed"), r.get("reason"))
            except Exception as e:  # keep going; failures are logged and retried on the next run
                fail += 1
                log.error("FAIL %s seq %s: %s", m["cik"], m["seq"], e)
                if "disk guard" in str(e):
                    raise
    log.info("done: %d ok, %d failed", ok, fail)


def step_ingest(workers=3):
    months = []
    for cik in _cohort().cik:
        months += discover.load_plan(cik) or []
    log.info("ingest: %d trust-months, %.1f GB free", len(months), ingest.free_gb())
    _run_months(months, True, workers)


def _plan_with_retry(cik, **kw):
    """Build a plan; months whose SEC index timed out are retried once, so a timeout never becomes a lasting gap."""
    rows = discover.plan_trust(cik, **kw)
    bad = {r["seq"] for r in rows if r.get("error")}
    if bad:
        kw2 = dict(kw, months=bad)
        fix = {r["seq"]: r for r in discover.plan_trust(cik, **kw2)}
        rows = [fix.get(r["seq"], r) if r.get("error") else r for r in rows]
    return rows


def step_loss_plan():
    t = discover.load_trusts()
    t = t[t.status == "finished"]
    for cik in t.cik:
        if discover.load_plan(cik, "loss"):
            continue
        try:
            rows = _plan_with_retry(cik, need_loan_files=False, months={6, 12, 24, 36, "last"})
            discover.save_plan(cik, rows, "loss")
        except Exception as e:
            log.error("loss-plan %s: %s", cik, e)
    log.info("loss plans done")


def step_loss_ingest(workers=4):
    months = []
    for p in config.STATE.glob("plan_loss_*.json"):
        months += json.loads(p.read_text())
    log.info("loss-ingest: %d certificates", len(months))
    _run_months(months, False, workers)


def step_collect():
    recs = [json.loads(p.read_text()) for p in ingest.RECON_DIR.glob("*.json")]
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "items"} for r in recs])
    df.to_parquet(config.CURATED / "months.parquet", index=False)
    items = pd.DataFrame([dict(i, cik=r["cik"], seq=r["seq"]) for r in recs for i in r.get("items", [])])
    if len(items):
        items.to_parquet(config.CURATED / "reconciliation_items.parquet", index=False)
    log.info("collected %d months, %d reconciliation items", len(df), len(items))


def step_rereconcile():
    """Recompute every stored month from local files with the current rules (and stamp the rule version)."""
    meta = {}
    for pf in config.STATE.glob("plan_*.json"):
        for row in json.loads(pf.read_text()):
            meta[(str(row["cik"]), int(row["seq"]))] = {k: row.get(k) for k in ("period", "duplicates", "amended", "gap_before")}
    n = 0
    for p in ingest.RECON_DIR.glob("*.json"):
        r = json.loads(p.read_text())
        r.update({k: v for k, v in meta.get((str(r["cik"]), int(r["seq"])), {}).items() if v is not None})
        cert, pq_path = ingest.paths(r)
        ingest.evaluate(r, cert, pq_path if pq_path.exists() else None)
        p.write_text(json.dumps(r))
        n += 1
    log.info("re-checked %d months with rules %s (run %s)", n, config.RULES_VERSION, config.RUN_ID)


def step_relabel():
    step_rereconcile()


def step_metrics():
    from . import metrics
    metrics.run()
    log.info("metrics written")


def step_loss_test():
    from . import loss_test
    t, d, res = loss_test.run()
    log.info("loss test: %d trusts, %d usable\n%s", len(t), len(d), res.to_string(index=False))


def step_gold():
    from . import gold
    r = gold.run()
    for m in r["months"]:
        log.info("gold %s m%s: hash match %s, loans %s/%s, %s values checked, %s mismatches",
                 m["cik"], m["seq"], m["hash_matches"], m["xml_loans"], m["parquet_loans"], m["values_checked"],
                 m["mismatches"])


def step_report():
    from . import report
    report.run()
    log.info("report written to reports/RESULTS.md")


PLAN_KEYS = (("report", "cert_url"), ("loan file", "loan_url"))


def plan_changes(cik, old, new):
    """Months whose report or loan file differs between two plans of one trust (or that only one plan has)."""
    old, new = {r["seq"]: r for r in old}, {r["seq"]: r for r in new}
    out = []
    for seq in sorted(set(old) | set(new)):
        o, n = old.get(seq, {}), new.get(seq, {})
        for what, key in PLAN_KEYS:
            if o.get(key) != n.get(key):
                why = n.get("report_from") if what == "report" else n.get("loan_rule")
                out.append({"cik": str(cik), "seq": seq, "period": n.get("period") or o.get("period"), "what": what,
                            "old": o.get(key), "new": n.get(key), "why": why})
    return out


def step_replan():
    """Plan every cohort trust again from SEC's list of filings, using the month each filing covers and corrected
    reports. Writes the new plans, keeps the old ones in data/state/plans_before_replan/<run id>/, and lists every
    month whose report or loan file changes in data/state/replan_changes.csv. Downloads nothing (see refresh).
    A month whose SEC index cannot be read now keeps its old plan row."""
    keep = config.STATE / "plans_before_replan" / config.RUN_ID
    changes = []
    for cik in _cohort().cik:
        old = discover.load_plan(cik) or []
        rows = discover.plan_trust(cik)
        before = {r["seq"]: r for r in old}
        for r in rows:
            if r.get("error"):
                log.warning("replan %s seq %03d: SEC could not be read now (%s); %s", cik, r["seq"], r["error"],
                            "kept the old plan row; run replan again later" if r["seq"] in before else "no old row")
        rows = [before[r["seq"]] if r.get("error") and r["seq"] in before else r for r in rows]
        changes += plan_changes(cik, old, rows)
        if old:
            keep.mkdir(parents=True, exist_ok=True)
            (keep / f"plan_full_{cik}.json").write_text(json.dumps(old, indent=1))
        discover.save_plan(cik, rows)
    out = pd.DataFrame(changes, columns=["cik", "seq", "period", "what", "old", "new", "why"])
    out.to_csv(config.STATE / "replan_changes.csv", index=False)
    log.info("replan: %d changes (%d reports, %d loan files); old plans kept in %s\n%s", len(out),
             int((out.what == "report").sum()), int((out.what == "loan file").sum()), keep,
             out.to_string(index=False) if len(out) else "")
    return out


def step_refresh():
    """Download what the plans now name but we do not have yet: a report into data/raw/<cik>/<accession>/, a loan
    file into the compressed store (pipeline.rebuild). Each is added to the manifest; a loan file that takes the place
    of an earlier one for the same month says so ("replaces"), and the earlier file and its Parquet are kept.
    Then run `python -m pipeline.rebuild` (converts and checks the new loan files) and `python -m pipeline.evidence`."""
    from . import edgar, rebuild
    lay = rebuild.Layout()
    have = {(m["cik"], m["seq"]): m for m in rebuild.plan()}
    reports = loans = 0
    for cik in _cohort().cik:
        for r in discover.load_plan(cik) or []:
            seq = int(r["seq"])
            cert = config.RAW / str(cik) / str(r["tend_accession"]) / "ex991.htm"
            if r.get("cert_url") and not cert.exists():
                n, h = edgar.download(r["cert_url"], cert)
                ingest._manifest({"cik": str(cik), "seq": seq, "kind": "ex99.1", "url": r["cert_url"], "bytes": n,
                                  "sha256": h})
                reports += 1
            now = have.get((str(cik), seq))
            if not r.get("loan_url") or (now and now["url"] == r["loan_url"]):
                continue
            m = {"cik": str(cik), "seq": seq, "url": r["loan_url"],
                 "loan_accession": rebuild.accession_from_url(r["loan_url"])}
            if now:
                m["replaces"] = now["url"]
            rec = rebuild.fetch(m, lay, expect_sha=False)
            line = {"cik": str(cik), "seq": seq, "kind": "ex102", "url": r["loan_url"], "bytes": rec["bytes"],
                    "sha256": rec["sha256"]}
            if now:
                line["replaces"] = now["url"]
            ingest._manifest(line)
            loans += 1
            log.info("refresh %s seq %03d: loan file %s%s", cik, seq, m["loan_accession"],
                     f" (replaces {now['loan_accession']})" if now else " (new month)")
    log.info("refresh: %d reports and %d loan files downloaded; next: python -m pipeline.rebuild, then "
             "python -m pipeline.evidence", reports, loans)
    return reports, loans


STEPS = {"cohort": step_cohort, "plan": step_plan, "ingest": step_ingest, "loss-plan": step_loss_plan,
         "loss-ingest": step_loss_ingest, "rereconcile": step_rereconcile, "collect": step_collect,
         "metrics": step_metrics, "loss-test": step_loss_test, "report": step_report}
EXTRA = {"trusts": step_trusts, "relabel": step_relabel, "gold": step_gold, "replan": step_replan,
         "refresh": step_refresh}

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    allsteps = {**STEPS, **EXTRA}
    for name in (STEPS if which == "all" else which.split(",")):
        log.info("=== step %s", name)
        allsteps[name]()
