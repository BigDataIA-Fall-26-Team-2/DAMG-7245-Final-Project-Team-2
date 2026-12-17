"""Rebuild the loan-level Parquet from fresh SEC downloads, in parallel, with the strict XML check on every month.

Like an assembly line: a few download threads in ONE program bring files in (one program, so the SEC limit of
8 requests per second in edgar.py holds), and several worker processes each take one month, convert it, and check it.

For every loan file listed in data/state/manifest.jsonl (the 599 months of the 12 cohort trusts):
  1. download it (edgar.download: declared User-Agent, rate limit, retries, written to a .part file first);
  2. confirm its SHA-256 equals the fingerprint recorded at the first download (the same file the SEC served before);
  3. keep the original compressed with zstd (about 25x smaller) in data/raw/ex102_zst/, delete the uncompressed copy;
  4. in a worker process: convert it with parse.py into data/curated/loan_month_v2/, then check it with xmlcheck.py.
     A month that cannot be converted or fails the check keeps no Parquet (a failed one is renamed *.failed.parquet).
Each month's record (bytes, seconds per step, peak memory, PASS/FAIL, differences) is appended to
data/state/rebuild/months.jsonl, and its full check report is saved in data/state/rebuild/checks/.
Re-running skips months that already PASSED and files already stored, so an interrupted run continues where it stopped.

Usage:  python -m pipeline.rebuild --gold        # the 5 kept XML files only, no download, separate output folder
        python -m pipeline.rebuild --limit 6     # the first 6 months not done yet (trial)
        python -m pipeline.rebuild               # every month not done yet
        python -m pipeline.rebuild --summary     # totals from the records
"""
import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import pyarrow as pa

from . import config, edgar

STORE = config.RAW / "ex102_zst"
DOWNLOADERS = 3
WORKERS = int(os.getenv("RTL_PIPELINE_WORKERS", "6"))   # fewer on a small server (deploy/pipeline.env)
ZSTD_LEVEL = 3
log = logging.getLogger("rebuild")
_wlock = threading.Lock()


class Layout:
    """Where one run writes. The --gold test writes to data/test_v2/ so the real folders are untouched."""

    def __init__(self, base=None):
        state = (base or config.STATE) / "rebuild"
        self.out = (base or config.CURATED) / "loan_month_v2"
        self.checks = state / "checks"
        self.months_log = state / "months.jsonl"
        self.store_log = state / "store.jsonl"
        self.runs_log = state / "runs.jsonl"
        self.text_log = state / "rebuild.log"
        for p in (self.out, self.checks):
            p.mkdir(parents=True, exist_ok=True)

    def parquet(self, cik, seq):
        return self.out / f"cik={cik}" / f"seq={seq:03d}.parquet"


def accession_from_url(url):
    a = url.rstrip("/").split("/")[-2]
    return f"{a[:10]}-{a[10:12]}-{a[12:]}"


def plan():
    """One entry per loan file in the manifest, in a stable order.

    A month appears once, unless a later line says which file it replaces ("replaces": the earlier url): that is
    how `run.py refresh` records the right month's loan file after `run.py replan` found it. The earlier line stays in
    the manifest as history. Two lines for one month without "replaces" still stop the run.
    No manifest yet (a new machine, before the first download) means no loan files, not an error."""
    months = {}
    for r in _read_jsonl(config.STATE / "manifest.jsonl"):
        if r["kind"] == "ex102":
            key = (r["cik"], int(r["seq"]))
            row = {"cik": r["cik"], "seq": int(r["seq"]), "url": r["url"], "sha256": r["sha256"],
                   "bytes": r["bytes"], "loan_accession": accession_from_url(r["url"])}
            if key in months:
                if not r.get("replaces") or r["replaces"] != months[key]["url"]:
                    raise ValueError(f"manifest lists loan file {key} twice")
                row["replaces"] = r["replaces"]
            months[key] = row
    return [months[k] for k in sorted(months)]


def store_path(m):
    """Where a month's original XML is kept, zstd-compressed. A replacing file gets its own name, so the file it
    replaces is kept too."""
    name = f"seq={m['seq']:03d}.xml.zst" if not m.get("replaces") else f"seq={m['seq']:03d}.{m['loan_accession']}.xml.zst"
    return STORE / f"cik={m['cik']}" / name


def replaced_path(lay, m):
    """Where the Parquet made from the replaced file is moved before the month is converted again."""
    old = accession_from_url(m["replaces"])
    return lay.out.parent / "loan_month_v2_replaced" / f"cik={m['cik']}" / f"seq={m['seq']:03d}.{old}.parquet"


def constants(m):
    return {"cik": m["cik"], "seq": str(m["seq"]), "loan_accession": m["loan_accession"]}


def _read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _append(path, row):
    with _wlock, open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def peak_memory_gb():
    """Highest memory this process has used so far (Windows: peak working set; Linux: max resident size)."""
    if os.name == "nt":
        import ctypes
        import ctypes.wintypes as w

        class PMC(ctypes.Structure):
            _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t)] + [(f"x{i}", ctypes.c_size_t) for i in range(6)]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = w.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(PMC), w.DWORD]
        k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return round(c.PeakWorkingSetSize / 1e9, 3)
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 3)   # Linux reports KB


def _open_source(path):
    path = Path(path)
    if path.suffix == ".zst":
        return pa.input_stream(str(path), compression="zstd")
    return open(path, "rb")


def work(job):
    """Runs in a worker process: convert one month, then check it independently. Returns the month's record."""
    from . import parse, xmlcheck
    out, src, report_path = Path(job["out"]), job["src"], Path(job["report"])
    rec = {"cik": job["cik"], "seq": job["seq"], "loan_accession": job["constants"]["loan_accession"],
           "worker_pid": os.getpid()}
    t0 = time.time()
    try:
        with _open_source(src) as f:
            rows, tags = parse.parse_ex102(f, out, job["constants"])
    except parse.ConversionError as e:
        rec.update(status="FAIL", stage="convert", error=str(e), convert_s=round(time.time() - t0, 1),
                   peak_memory_gb=peak_memory_gb())
        return rec
    t1 = time.time()
    failed = out.with_suffix(".failed.parquet")
    try:
        with _open_source(src) as f:
            report = xmlcheck.check(f, out, job["constants"])
    except BaseException:
        out.replace(failed)                   # never leave an unchecked Parquet where readers look
        raise
    t2 = time.time()
    report.update(cik=job["cik"], seq=job["seq"], source=str(src), parquet=str(out))
    report_path.write_text(json.dumps(report, indent=1))
    if report["status"] != "PASS":
        out.replace(failed)
    else:
        failed.unlink(missing_ok=True)        # an older failed attempt of this month is no longer relevant
    rec.update(status=report["status"], stage="check", rows=rows, tags=tags, parquet_mb=round(out.stat().st_size / 1e6, 2)
               if out.exists() else None, values_compared=sum(report["values_compared"].values()),
               differences=report["differences"], warnings=report["warnings"]["duplicate_loan_ids"]
               + sum(report["warnings"]["loans_missing_required"].values()),
               convert_s=round(t1 - t0, 1), check_s=round(t2 - t1, 1), peak_memory_gb=peak_memory_gb())
    return rec


def _done(log_rows):
    """Whether a month already passed with the file the manifest now names. Months logged before records carried
    the loan accession count as done for their original file only, so a replaced month is converted again."""
    passed = {(r["cik"], r["seq"]) for r in log_rows if r["status"] == "PASS"}
    passed_file = {(r["cik"], r["seq"], r.get("loan_accession")) for r in log_rows if r["status"] == "PASS"}
    return lambda m: ((m["cik"], m["seq"], m["loan_accession"]) in passed_file if m.get("replaces")
                      else (m["cik"], m["seq"]) in passed)


def _stored(rec, m):
    """The compressed copy a store record names, or None. A record written on another machine (a Windows laptop
    whose files were copied to S3) names a path that does not exist here: look in this machine's store instead."""
    for path in (Path(rec["stored_at"]), store_path(m)):
        if path.exists():
            return path
    return None


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def fetch(m, lay, expect_sha=True):
    """Download one loan file, confirm its fingerprint, store it compressed. Returns the store record.
    expect_sha=False: a new file (run.py refresh) whose fingerprint is not known yet; it is recorded as downloaded."""
    if shutil.disk_usage(config.DATA).free / 1e9 < config.MIN_FREE_DISK_GB:
        raise RuntimeError("disk guard: less than %d GB free" % config.MIN_FREE_DISK_GB)
    raw = config.RAW / "_rebuild_tmp" / f"{m['cik']}_{m['seq']:03d}.xml"
    t0 = time.time()
    n, sha = edgar.download(m["url"], raw)
    t1 = time.time()
    rec = {"cik": m["cik"], "seq": m["seq"], "bytes": n, "sha256": sha, "download_s": round(t1 - t0, 1),
           "sha_matches_manifest": sha == m.get("sha256") if expect_sha else None}
    if expect_sha and sha != m["sha256"]:
        keep = config.RAW / "ex102_sha_mismatch" / raw.name
        keep.parent.mkdir(parents=True, exist_ok=True)
        raw.replace(keep)
        rec["kept_at"] = str(keep)
        return rec
    zst = store_path(m)
    zst.parent.mkdir(parents=True, exist_ok=True)
    data = raw.read_bytes()
    packed = pa.Codec("zstd", compression_level=ZSTD_LEVEL).compress(data, asbytes=True)
    part = zst.with_suffix(".zst.part")
    part.write_bytes(packed)
    part.replace(zst)
    raw.unlink()
    rec.update(zst_bytes=len(packed), compress_s=round(time.time() - t1, 1), stored_at=str(zst),
               stored_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    _append(lay.store_log, rec)
    return rec


def _job(m, src, lay):
    return {"cik": m["cik"], "seq": m["seq"], "src": str(src), "constants": constants(m),
            "out": str(lay.parquet(m["cik"], m["seq"])),
            "report": str(lay.checks / f"{m['cik']}_{m['seq']:03d}.json")}


def run(limit=None, gold=False, workers=WORKERS, downloaders=DOWNLOADERS):
    lay = Layout(config.DATA / "test_v2" if gold else None)
    _setup_logging(lay)
    months = plan()
    if gold:
        have = {(p.name.split("_")[0], int(p.name.split("_")[1])): p for p in (config.RAW / "gold").glob("*_ex102.xml")}
        months = [m for m in months if (m["cik"], m["seq"]) in have]
    done = _done(_read_jsonl(lay.months_log))
    todo = [m for m in months if not done(m) or not lay.parquet(m["cik"], m["seq"]).exists()]
    todo = todo[:limit] if limit else todo
    for m in todo:                                   # keep the Parquet of a replaced file instead of overwriting it
        old = lay.parquet(m["cik"], m["seq"])
        keep = replaced_path(lay, m) if m.get("replaces") else None
        if keep and old.exists() and not keep.exists():   # kept already: what is there now is a new, unfinished try
            keep.parent.mkdir(parents=True, exist_ok=True)
            old.replace(keep)
    stored = {(r["cik"], r["seq"]): r for r in _read_jsonl(lay.store_log)}
    run_rec = {"started_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "gold": gold,
               "months_planned": len(months), "months_todo": len(todo), "workers": workers, "downloaders": downloaders}
    log.info("rebuild: %d months in plan, %d to do, %d workers, %d download threads", len(months), len(todo),
             workers, downloaders)
    t_start = time.time()
    results, futures, lock = [], [], threading.Lock()

    def finished(fut, m):
        try:
            rec = fut.result()
        except Exception as e:                       # a worker crashed: record it, keep going
            rec = {"cik": m["cik"], "seq": m["seq"], "status": "FAIL", "stage": "worker", "error": repr(e)}
        rec["finished_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        _append(lay.months_log, rec)
        with lock:
            results.append(rec)
            k = len(results)
        log.info("[%d/%d] %s seq %03d %s rows=%s diffs=%s convert=%ss check=%ss mem=%sGB %s", k, len(todo), m["cik"],
                 m["seq"], rec["status"], rec.get("rows"), rec.get("differences"), rec.get("convert_s"),
                 rec.get("check_s"), rec.get("peak_memory_gb"), rec.get("error", ""))

    with ProcessPoolExecutor(workers, max_tasks_per_child=1) as pool:
        def submit(m, src):
            fut = pool.submit(work, _job(m, src, lay))
            fut.add_done_callback(lambda f, m=m: finished(f, m))
            futures.append(fut)

        def get(m):
            try:
                rec = fetch(m, lay)
            except Exception as e:
                rec = {"cik": m["cik"], "seq": m["seq"], "status": "DOWNLOAD_FAILED", "error": repr(e)}
                finished_download_failed(rec)
                return rec
            if not rec["sha_matches_manifest"]:
                finished_download_failed({**rec, "status": "SHA_MISMATCH"})
                return rec
            log.info("stored %s seq %03d: %.0f MB in %.1fs -> %.1f MB", m["cik"], m["seq"], rec["bytes"] / 1e6,
                     rec["download_s"], rec["zst_bytes"] / 1e6)
            submit(m, rec["stored_at"])
            return rec

        def finished_download_failed(rec):
            rec["finished_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            _append(lay.months_log, rec)
            with lock:
                results.append(rec)
            log.error("%s seq %03d %s %s", rec["cik"], rec["seq"], rec["status"], rec.get("error", ""))

        with ThreadPoolExecutor(downloaders) as dl:
            for m in todo:
                key = (m["cik"], m["seq"])
                if gold:
                    src = have[key]
                    if _sha256(src) != m["sha256"]:
                        finished_download_failed({"cik": m["cik"], "seq": m["seq"], "status": "SHA_MISMATCH"})
                        continue
                    submit(m, src)
                elif key in stored and _stored(stored[key], m) and stored[key]["sha256"] == m["sha256"]:
                    submit(m, str(_stored(stored[key], m)))  # already downloaded earlier: no new download
                else:
                    dl.submit(get, m)
        for f in list(futures):
            try:
                f.result()
            except Exception:
                pass
    deadline = time.time() + 60
    while len(results) < len(todo) and time.time() < deadline:   # let the last callbacks finish writing
        time.sleep(0.2)
    if len(results) < len(todo):
        log.error("%d months have no record (a download thread failed unexpectedly); re-run to retry them",
                  len(todo) - len(results))
    wall = time.time() - t_start
    run_rec.update(finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                   wall_s=round(wall, 1), **_counts(results))
    _append(lay.runs_log, run_rec)
    log.info("run finished in %.1f min: %s", wall / 60, _counts(results))
    return run_rec


def _counts(results):
    c = {}
    for r in results:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return {"status_counts": c}


def summary(gold=False):
    lay = Layout(config.DATA / "test_v2" if gold else None)
    latest = {}
    for r in _read_jsonl(lay.months_log):
        latest[(r["cik"], r["seq"])] = r
    store = {(r["cik"], r["seq"]): r for r in _read_jsonl(lay.store_log)}
    recs = list(latest.values())
    ok = [r for r in recs if r["status"] == "PASS"]
    s = {
        "months_with_a_record": len(recs),
        "PASS": len(ok),
        "not_PASS": sorted([(r["cik"], r["seq"], r["status"], r.get("error", "")[:120]) for r in recs
                            if r["status"] != "PASS"]),
        "rows": sum(r.get("rows", 0) for r in ok),
        "values_compared": sum(r.get("values_compared", 0) for r in ok),
        "differences_in_passed_months": sum(r.get("differences", 0) for r in ok),
        "months_with_source_warnings": sum(1 for r in ok if r.get("warnings")),
        "parquet_GB": round(sum(r.get("parquet_mb") or 0 for r in ok) / 1e3, 2),
        "downloaded_files": len(store),
        "downloaded_GB": round(sum(r["bytes"] for r in store.values()) / 1e9, 2),
        "stored_zst_GB": round(sum(r.get("zst_bytes", 0) for r in store.values()) / 1e9, 2),
        "download_s_total": round(sum(r["download_s"] for r in store.values()), 1),
        "convert_s_total": round(sum(r.get("convert_s", 0) for r in ok), 1),
        "check_s_total": round(sum(r.get("check_s", 0) for r in ok), 1),
        "peak_memory_gb_max_one_month": max((r.get("peak_memory_gb", 0) for r in recs), default=0),
        "runs": _read_jsonl(lay.runs_log),
    }
    return s


def _setup_logging(lay):
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, logging.FileHandler) for h in root.handlers):
        fh = logging.FileHandler(lay.text_log, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", action="store_true", help="only the 5 kept XML files, no download, test folder")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--downloaders", type=int, default=DOWNLOADERS)
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    if a.summary:
        print(json.dumps(summary(a.gold), indent=1))
    else:
        run(limit=a.limit, gold=a.gold, workers=a.workers, downloaders=a.downloaders)
        print(json.dumps(summary(a.gold), indent=1))
