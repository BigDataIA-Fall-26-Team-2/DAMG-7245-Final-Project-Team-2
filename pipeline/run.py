"""Command-line runner. The daily timer runs `daily`; the other steps are run by hand.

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
  python -m pipeline.run daily           # the daily run: new or corrected filings -> download, convert, check, evidence
                                         # (with RTL_PIPELINE_S3 set: pull from S3 first, publish to S3 after a clean run)
"""
import datetime as dt
import json
import logging
import sys
import time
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


def replan_trust(cik, keep):
    """Plan one trust again (see step_replan); the old plan is copied into `keep` first.
    Returns (changes, unreadable): unreadable = the months whose SEC index could not be read now."""
    old = discover.load_plan(cik) or []
    rows = discover.plan_trust(cik)
    before = {r["seq"]: r for r in old}
    unreadable = [r["seq"] for r in rows if r.get("error")]
    for r in rows:
        if r.get("error"):
            log.warning("replan %s seq %03d: SEC could not be read now (%s); %s", cik, r["seq"], r["error"],
                        "kept the old plan row; run replan again later" if r["seq"] in before else "no old row")
    rows = [before[r["seq"]] if r.get("error") and r["seq"] in before else r for r in rows]
    if old:
        keep.mkdir(parents=True, exist_ok=True)
        (keep / f"plan_full_{cik}.json").write_text(json.dumps(old, indent=1))
    discover.save_plan(cik, rows)
    return plan_changes(cik, old, rows), unreadable


def step_replan():
    """Plan every cohort trust again from SEC's list of filings, using the month each filing covers and corrected
    reports. Writes the new plans, keeps the old ones in data/state/plans_before_replan/<run id>/, and lists every
    month whose report or loan file changes in data/state/replan_changes.csv. Downloads nothing (see refresh).
    A month whose SEC index cannot be read now keeps its old plan row."""
    keep = config.STATE / "plans_before_replan" / config.RUN_ID
    changes = []
    for cik in _cohort().cik:
        changes += replan_trust(cik, keep)[0]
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
    A file that cannot be downloaded now is logged and skipped; the next run tries it again, because it is still
    missing. Returns (reports, loan files, failures); `python -m pipeline.run refresh` then exits with code 1 when
    any file was not downloaded, after trying all the others.
    Then run `python -m pipeline.rebuild` (converts and checks the new loan files) and `python -m pipeline.evidence`."""
    from . import edgar, rebuild
    lay = rebuild.Layout()
    have = {(m["cik"], m["seq"]): m for m in rebuild.plan()}
    reports = loans = 0
    failed = []

    def could_not(cik, seq, what, url, e):
        failed.append({"cik": str(cik), "seq": seq, "file": what, "url": url, "error": str(e)[:300]})
        log.error("refresh %s seq %03d: %s not downloaded now (%s); the next run tries again", cik, seq, what, e)

    for cik in _cohort().cik:
        for r in discover.load_plan(cik) or []:
            seq = int(r["seq"])
            cert = config.RAW / str(cik) / str(r["tend_accession"]) / "ex991.htm"
            if r.get("cert_url") and not cert.exists():
                try:
                    n, h = edgar.download(r["cert_url"], cert)
                except Exception as e:
                    could_not(cik, seq, "report", r["cert_url"], e)
                else:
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
            try:
                rec = rebuild.fetch(m, lay, expect_sha=False)
            except Exception as e:
                could_not(cik, seq, "loan file", r["loan_url"], e)
                continue
            line = {"cik": str(cik), "seq": seq, "kind": "ex102", "url": r["loan_url"], "bytes": rec["bytes"],
                    "sha256": rec["sha256"]}
            if now:
                line["replaces"] = now["url"]
            ingest._manifest(line)
            loans += 1
            log.info("refresh %s seq %03d: loan file %s%s", cik, seq, m["loan_accession"],
                     f" (replaces {now['loan_accession']})" if now else " (new month)")
    log.info("refresh: %d reports and %d loan files downloaded, %d not downloaded now; next: python -m pipeline.rebuild,"
             " then python -m pipeline.evidence", reports, loans, len(failed))
    return reports, loans, failed


REPORT_AND_LOAN_FORMS = ("10-D", "10-D/A") + discover.LOAN_FORMS


def filings_now(cik):
    """Accession numbers of a trust's reports and loan files (10-D, 10-D/A, ABS-EE, ABS-EE/A) on SEC's list now:
    one request to the submissions API (two for a trust with more than about 1,000 filings)."""
    _, f = discover._filings(cik)
    return sorted(f[f.form.isin(REPORT_AND_LOAN_FORMS)].accessionNumber)


def step_daily():
    """The daily run, started by the timer (or by hand to catch up):
      1. ask SEC for each cohort trust's list of filings, and plan again only a trust that has a report or loan filing
         the last complete plan did not have (data/state/daily/seen_filings.json); a trust with no plan is planned;
      2. download the reports and loan files the plans name but we do not have yet (step_refresh);
      3. convert and check every loan file that is not done yet (pipeline.rebuild);
      4. check every month's numbers against its report again (pipeline.evidence). Every month, not only new ones:
         the app serves one run at a time (one run_id and check time for all rows), and a new month can change the
         explanation of the month before it (a loan whose payments were extended shows in the next month's file).
    If SEC cannot be reached for any trust (SEC or our connection is down), steps 2-4 are skipped. If something else
    fails (one trust's SEC list, its planning, a download or a loan file check), steps 2 and 3 still run for the rest,
    but step 4 is skipped. Either way the last published results keep their check time, so after 24 hours the app says
    they may be out of date, instead of calling numbers fresh that nobody compared with SEC that day (the app reads
    one check time for every trust). The next run in which everything works publishes new results.
    Appends one record to data/state/daily/runs.jsonl and returns it. "ok" is False when anything failed; the command
    then exits with code 1, so the timer can raise an alert. Each failed file or month is tried again on the next run.
    A second run with nothing new on SEC downloads nothing and changes only the check time."""
    from . import evidence, rebuild
    t0 = time.time()
    folder = config.STATE / "daily"
    folder.mkdir(parents=True, exist_ok=True)
    seen_file = folder / "seen_filings.json"
    seen = json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.exists() else {}
    rec = {"run_id": config.RUN_ID, "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "trusts": 0, "trusts_planned_again": [], "filings_not_seen_before": 0, "plan_changes": 0, "problems": []}
    problems = rec["problems"]
    keep = config.STATE / "plans_before_replan" / config.RUN_ID
    answered = 0

    for cik in _cohort().cik:                                        # 1. anything new on SEC?
        rec["trusts"] += 1
        try:
            now = filings_now(cik)
        except Exception as e:
            problems.append(f"{cik}: SEC's list of filings could not be read now ({e})")
            continue
        answered += 1
        new = sorted(set(now) - set(seen.get(cik, [])))
        if not new and discover.load_plan(cik):
            continue
        try:
            changes, unreadable = replan_trust(cik, keep)
        except Exception as e:
            problems.append(f"{cik}: planning failed ({e}); the old plan is kept")
            continue
        rec["trusts_planned_again"].append(cik)
        rec["filings_not_seen_before"] += len(new)
        rec["plan_changes"] += len(changes)
        for c in changes:
            log.info("daily %s seq %03d (%s): %s %s -> %s (%s)", c["cik"], c["seq"], c["period"], c["what"], c["old"],
                     c["new"], c["why"])
        if unreadable:                       # not remembered as seen, so this trust is planned again next run
            problems.append(f"{cik}: SEC could not show months {unreadable} now; planned again on the next run")
        else:
            seen[cik] = now
    part = seen_file.with_suffix(".json.part")
    part.write_text(json.dumps(seen, indent=1), encoding="utf-8")
    part.replace(seen_file)

    if rec["trusts"] and not answered:
        problems.append("SEC could not be reached for any trust, so nothing was downloaded or checked again; the last "
                        "results keep their check time, and the app calls them out of date after 24 hours")
    else:
        try:                                                         # 2. download
            rec["reports_downloaded"], rec["loan_files_downloaded"], failed = step_refresh()
            problems += [f"{f['cik']} seq {f['seq']:03d}: {f['file']} not downloaded ({f['error']})" for f in failed]
        except Exception as e:
            problems.append(f"download step stopped: {e}")
        try:                                                         # 3. convert and check
            rec["loan_file_checks"] = rebuild.run()["status_counts"]
            bad = {k: v for k, v in rec["loan_file_checks"].items() if k != "PASS"}
            if bad:
                problems.append(f"loan files not converted or not passing the check: {bad} "
                                "(see data/state/rebuild/months.jsonl)")
        except Exception as e:
            problems.append(f"convert step stopped: {e}")
        if problems:                                                 # 4. evidence, every month: only after a full check
            problems.append("evidence not published: the last published results keep their check time, so after 24 "
                            "hours the app calls them out of date. New results are published only when every trust's "
                            "SEC list, planning, downloads and loan file checks work in the same run")
        else:
            try:
                if rebuild.plan():
                    ev = evidence.run()
                    rec["evidence"] = {k: v for k, v in ev.items() if k == "months" or k.endswith(" months")}
                else:
                    problems.append("no loan files yet, so no evidence was written")
            except Exception as e:
                problems.append(f"evidence step stopped: {e}")

    rec.update(finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               seconds=round(time.time() - t0, 1), ok=not problems)
    with open(folder / "runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    (log.info if rec["ok"] else log.error)("daily run %s: %s", "finished" if rec["ok"] else "had problems",
                                           json.dumps(rec, indent=1))
    return rec


STEPS = {"cohort": step_cohort, "plan": step_plan, "ingest": step_ingest, "loss-plan": step_loss_plan,
         "loss-ingest": step_loss_ingest, "rereconcile": step_rereconcile, "collect": step_collect,
         "metrics": step_metrics, "loss-test": step_loss_test, "report": step_report}
EXTRA = {"trusts": step_trusts, "relabel": step_relabel, "gold": step_gold, "replan": step_replan,
         "refresh": step_refresh, "daily": step_daily}


def main(argv):
    """Run the steps named in argv[0] (comma-separated; none or "all" = every step in STEPS) and return the exit
    code: 1 when `daily` had a problem or `refresh` could not download a file, so the timer or a shell chain such as
    `refresh && python -m pipeline.rebuild` stops there; otherwise 0.
    With RTL_PIPELINE_S3 set (the server), `daily` first pulls the files from S3 and, only when the run had no
    problem, publishes the changed files back (pipeline.s3sync); a failed pull or publish also exits with code 1."""
    from . import s3sync
    which = argv[0] if argv else "all"
    allsteps = {**STEPS, **EXTRA}
    for name in (STEPS if which == "all" else which.split(",")):
        log.info("=== step %s", name)
        cloud = name == "daily" and s3sync.target() is not None
        try:
            if cloud:
                s3sync.pull()
            out = allsteps[name]()
            if (name == "daily" and not out["ok"]) or (name == "refresh" and out[2]):
                if cloud:
                    log.error("daily had a problem: nothing was published to S3; the app keeps the last results")
                return 1
            if cloud:
                s3sync.publish()
        except Exception:
            if not cloud:
                raise
            log.exception("daily with S3 failed")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
