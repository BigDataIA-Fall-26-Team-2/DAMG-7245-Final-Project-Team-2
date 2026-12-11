"""Ingest one trust-month: download certificate + loan file, hash, parse to Parquet, reconcile. Idempotent."""
import datetime as dt
import json
import shutil
import threading
from pathlib import Path

from . import certs, config, edgar, parse, reconcile

_mlock = threading.Lock()
MANIFEST = config.STATE / "manifest.jsonl"
RECON_DIR = config.STATE / "recon"
RECON_DIR.mkdir(parents=True, exist_ok=True)


def free_gb(path=config.DATA):
    return shutil.disk_usage(path).free / 1e9


def _manifest(row):
    row["retrieved_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with _mlock, open(MANIFEST, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _stamp(out):
    out.update(rules_version=config.RULES_VERSION, code_hash=config.code_hash(), run_id=config.RUN_ID,
               checked_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    return out


def evaluate(out, cert_path, pq_path=None):
    """(Re)compute everything derived from the local files for one month. No downloads."""
    spans, text, lab = [], None, {}
    if cert_path is not None and cert_path.exists():
        text = certs.to_text(cert_path.read_text(encoding="utf-8", errors="ignore"))
        spans = certs.number_spans(text)
        lab = certs.labeled(text)
    out.update({"cnl_pct": lab.get("cnl_pct"), "cnl_rule": lab.get("cnl_rule"),
                "dq60_pct": lab.get("dq60_pct"), "dq60_rule": lab.get("dq60_rule")})
    if pq_path is not None and pq_path.exists():
        totals = reconcile.loan_totals(pq_path)
        period_ok = reconcile.period_matches(totals, out.get("report_date"))
        if spans:
            passed, reason, items, _ = reconcile.reconcile(totals, spans, text, period_ok=period_ok, trust=out.get("trust"))
        else:
            passed, reason, items = False, "no certificate", []
        out.update({"loan_rows": totals["rows"], "end_balance": totals["end_balance"],
                    "loan_period_end": totals.get("period_end"), "period_ok": period_ok,
                    "passed": passed, "reason": reason, "items": items})
    return _stamp(out)


def paths(m):
    cert = config.RAW / m["cik"] / m["tend_accession"] / "ex991.htm"
    pq_path = config.LOAN_MONTH / f"cik={m['cik']}" / f"seq={m['seq']:03d}.parquet"
    return cert, pq_path


def ingest_month(m: dict, with_loans=True):
    cik, seq = m["cik"], m["seq"]
    done = RECON_DIR / f"{cik}_{seq:03d}.json"
    cert_path, pq_path = paths(m)
    meta = {k: m.get(k) for k in ("period", "duplicates", "amended", "gap_before")}
    if done.exists():
        prev = json.loads(done.read_text())
        need_loans = with_loans and m.get("loan_url") and not pq_path.exists()
        if not need_loans:
            if prev.get("rules_version") != config.RULES_VERSION:   # rules changed: recompute from local files
                prev.update({k: v for k, v in meta.items() if v is not None})
                prev = evaluate(prev, cert_path, pq_path if pq_path.exists() else None)
                done.write_text(json.dumps(prev))
            return prev
    out = {"cik": cik, "trust": m["trust"], "seq": seq, "n_reports": m["n_reports"], "filed": m["filed"],
           "report_date": m["report_date"], "tend_accession": m["tend_accession"], **meta}

    # 1) certificate (small; kept as filed)
    if m.get("cert_url") and not cert_path.exists():
        n, h = edgar.download(m["cert_url"], cert_path)
        _manifest({"cik": cik, "seq": seq, "kind": "ex99.1", "url": m["cert_url"], "bytes": n, "sha256": h})
    out["cert_found"] = cert_path.exists()

    # 2) loan file -> Parquet; XML kept only if the month is held back (or is a gold sample)
    xp = None
    if with_loans and m.get("loan_url") and not pq_path.exists():
        if free_gb() < config.MIN_FREE_DISK_GB:
            raise RuntimeError(f"disk guard: only {free_gb():.1f} GB free")
        xp = config.RAW / cik / m["loan_accession"] / "ex102.xml"
        n, h = edgar.download(m["loan_url"], xp)
        rows, fields = parse.parse_ex102(xp, pq_path, {"cik": cik, "seq": str(seq), "loan_accession": m["loan_accession"]})
        _manifest({"cik": cik, "seq": seq, "kind": "ex102", "url": m["loan_url"], "bytes": n, "sha256": h,
                   "rows": rows, "fields": fields})

    out = evaluate(out, cert_path, pq_path if (with_loans and pq_path.exists()) else None)
    if xp is not None and config.DELETE_XML_AFTER_PARSE and not (config.KEEP_XML_IF_HELD and out.get("passed") is False):
        xp.unlink(missing_ok=True)
    done.write_text(json.dumps(out))
    return out
