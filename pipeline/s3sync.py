"""Keep the pipeline's files in S3, so a server can run the daily job without keeping its own copy (issue #57).

With RTL_PIPELINE_S3=s3://bucket/prefix set, `python -m pipeline.run daily` does three things:
  1. pull: download the files S3 has and this machine does not, or whose S3 copy changed since this machine
     last synced. A local file that a run changed but did not publish is kept.
  2. the daily run itself (pipeline.run.step_daily).
  3. publish, only when the run had no problem: upload every file that changed. S3 checks each upload against
     the file's SHA-256 and refuses it if they differ. The two evidence files go last, after everything else
     has been uploaded, so the app never loads a run whose loan files are missing.
     If the run had a problem, nothing is uploaded, and the app keeps the last good results.
Without the variable (a laptop run), the daily run works on the local folders only, as before.

By hand:  python -m pipeline.s3sync pull       (needs RTL_PIPELINE_S3)
          python -m pipeline.s3sync publish    (from a laptop: copies its files to S3 the first time)

What is copied (the path under data/ is the path under the S3 prefix):
  - the state the daily run needs: cohort, manifest, plans, rebuild and evidence records, daily records;
  - the compressed original loan files (raw/ex102_zst) and the cohort trusts' servicer reports (raw/<cik>/);
  - the loan Parquet (curated/loan_month_v2) and the evidence.
Logs, scratch folders, the prototype's other trusts, the gold-test files and the earlier versions of replaced
months (curated/loan_month_v2_replaced, kept only on the machine that made them) are not copied.

data/state/s3_sync.json remembers, for each file, the SHA-256 and S3 ETag (S3's own tag for the stored copy) of
the copy in S3. A file is uploaded only when its SHA-256 differs from that copy. It is downloaded only when it is
missing here or its ETag in S3 changed.
"""
import base64
import csv
import hashlib
import io
import json
import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from fnmatch import fnmatchcase
from urllib.parse import urlsplit

from contracts.publication import generation
from . import config

log = logging.getLogger(__name__)
ENV = "RTL_PIPELINE_S3"
THREADS = 8
STATE_FILES = ("state/cohort.csv", "state/manifest.jsonl", "state/plan_full_*.json",
               "state/rebuild/*.jsonl", "state/rebuild/checks/*.json", "state/evidence/*.jsonl", "state/daily/*")
DATA_FILES = ("raw/ex102_zst/*/*", "curated/loan_month_v2/*/*", "curated/evidence/*.parquet")
EVIDENCE = ("curated/evidence/evidence.parquet", "curated/evidence/evidence_months.parquet")


def target():
    """(bucket, prefix) from RTL_PIPELINE_S3, or None when it is not set."""
    uri = os.getenv(ENV, "").strip()
    if not uri:
        return None
    loc = urlsplit(uri)
    prefix = loc.path.strip("/")
    if loc.scheme != "s3" or not loc.netloc or not prefix or loc.query or loc.fragment:
        raise ValueError(f"{ENV} must look like s3://bucket/prefix, not {uri!r}")
    return loc.netloc, prefix


def _matches(rel, patterns):
    """Whether a path under data/ matches one of the patterns, folder by folder (a * never crosses a /)."""
    parts = rel.split("/")
    return any(len(p.split("/")) == len(parts) and all(map(fnmatchcase, parts, p.split("/"))) for p in patterns)


def _cohort_reports():
    """The servicer report folders of the cohort trusts (raw/<cik>/<accession>/), from state/cohort.csv."""
    path = config.STATE / "cohort.csv"
    if not path.exists():
        return ()
    with open(path, newline="", encoding="utf-8") as f:
        return tuple(f"raw/{row['cik']}/*/*" for row in csv.DictReader(f))


def _index_path():
    return config.STATE / "s3_sync.json"


def _load_index():
    path = _index_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _save_index(index):
    path = _index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(index, indent=0, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def _client():
    import boto3
    return boto3.client("s3")


def _listing(client, bucket, prefix, patterns):
    found = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix + "/"):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(prefix) + 1:]
            if _matches(rel, patterns):
                found[rel] = obj
    if _matches(EVIDENCE[0], patterns):
        folder = generation(client, bucket, f"{prefix}/curated/evidence")
        if folder:
            for rel in EVIDENCE:
                key = f"{prefix}/curated/evidence/{folder}{rel.split('/')[-1]}"
                found[rel] = {"Key": key, "ETag": client.head_object(Bucket=bucket, Key=key)["ETag"]}
    return found


def _parallel(fn, items):
    """Run fn on every item with a few threads; raise the first error after all have finished."""
    with ThreadPoolExecutor(THREADS) as pool:
        for future in [pool.submit(fn, item) for item in items]:
            future.result()


def pull(client=None):
    """Download what S3 has and this machine does not, or what changed in S3 since this machine last synced.
    Returns {"downloaded": n, "kept": n}."""
    bucket, prefix = target()
    client = client or _client()
    index, lock = _load_index(), threading.Lock()
    counts = {"downloaded": 0, "kept": 0}

    def get(item):
        rel, obj = item
        local = config.DATA / rel
        resp = client.get_object(Bucket=bucket, Key=obj["Key"])
        local.parent.mkdir(parents=True, exist_ok=True)
        part = local.with_name(local.name + ".part")
        h = hashlib.sha256()
        with closing(resp["Body"]) as body, open(part, "wb") as f:
            while chunk := body.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
        sha, want = h.hexdigest(), resp.get("Metadata", {}).get("sha256")
        if want and want != sha:
            part.unlink()
            raise RuntimeError(f"s3://{bucket}/{obj['Key']}: downloaded SHA-256 {sha} is not the uploaded {want}")
        os.replace(part, local)
        stat = local.stat()
        with lock:
            index[rel] = {"sha256": sha, "etag": resp["ETag"], "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
            counts["downloaded"] += 1

    try:
        # The state first: it holds the cohort, which says which trusts' reports to download next.
        for patterns in (lambda: STATE_FILES, lambda: DATA_FILES + _cohort_reports()):
            todo = []
            for rel, obj in sorted(_listing(client, bucket, prefix, patterns()).items()):
                if (config.DATA / rel).exists() and index.get(rel, {}).get("etag") == obj["ETag"]:
                    counts["kept"] += 1     # S3 unchanged since our last sync: keep ours, even if a run changed it
                else:
                    todo.append((rel, obj))
            _parallel(get, todo)
    finally:
        _save_index(index)
    log.info("s3 pull from s3://%s/%s: %d files downloaded, %d already here", bucket, prefix,
             counts["downloaded"], counts["kept"])
    return counts


def _local_files(patterns):
    return sorted({p.relative_to(config.DATA).as_posix() for pattern in patterns for p in config.DATA.glob(pattern)
                   if p.is_file()})


def publish(client=None):
    """Upload every copied file that changed since it was last synced; the two evidence files last.
    Returns {"uploaded": n, "unchanged": n}."""
    bucket, prefix = target()
    client = client or _client()
    index, lock = _load_index(), threading.Lock()
    counts = {"uploaded": 0, "unchanged": 0}

    def changed(rel):
        """The file's SHA-256 if it differs from the copy in S3, else None (same size and time: not hashed again)."""
        stat, known = (config.DATA / rel).stat(), index.get(rel, {})
        if (known.get("size"), known.get("mtime_ns")) == (stat.st_size, stat.st_mtime_ns):
            return None
        sha = _sha256(config.DATA / rel)
        if known.get("sha256") == sha:
            with lock:
                index[rel] = {**known, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
            return None
        return sha

    def put(item, destination=None):
        rel, sha = item
        local = config.DATA / rel
        stat = local.stat()
        with open(local, "rb") as f:
            resp = client.put_object(Bucket=bucket, Key=f"{prefix}/{destination or rel}", Body=f, Metadata={"sha256": sha},
                                     ChecksumSHA256=base64.b64encode(bytes.fromhex(sha)).decode())
        entry = {"sha256": sha, "etag": resp["ETag"], "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        if destination:
            return entry
        with lock:
            index[rel] = entry
            counts["uploaded"] += 1

    try:
        files = _local_files(STATE_FILES + DATA_FILES + _cohort_reports())
        todo = {rel: sha for rel in files if (sha := changed(rel))}
        counts["unchanged"] = len(files) - len(todo)
        if any(rel in files for rel in EVIDENCE) and not all(rel in files for rel in EVIDENCE):
            raise ValueError("Incomplete evidence pair")
        _parallel(put, [(rel, sha) for rel, sha in todo.items() if rel not in EVIDENCE])
        if any(rel in todo for rel in EVIDENCE):
            hashes = {rel: _sha256(config.DATA / rel) for rel in EVIDENCE}
            digest = hashlib.sha256("".join(hashes.values()).encode()).hexdigest()
            pending = {}
            for rel, sha in hashes.items():
                key = f"curated/evidence/runs/{digest}/{rel.split('/')[-1]}"
                pending[rel] = put((rel, sha), key)
            # Only the single pointer PUT makes the new generation visible.
            payload = digest.encode()
            checksum = hashlib.sha256(payload)
            client.put_object(Bucket=bucket, Key=f"{prefix}/curated/evidence/current.txt",
                              Body=io.BytesIO(payload), Metadata={"sha256": checksum.hexdigest()},
                              ChecksumSHA256=base64.b64encode(checksum.digest()).decode())
            index.update(pending)
            counts["uploaded"] += len(pending)
            counts["unchanged"] = len(files) - counts["uploaded"]
    finally:
        _save_index(index)
    log.info("s3 publish to s3://%s/%s: %d files uploaded, %d unchanged", bucket, prefix,
             counts["uploaded"], counts["unchanged"])
    return counts


def main(argv):
    if len(argv) != 1 or argv[0] not in ("pull", "publish"):
        print(__doc__)
        return 2
    if target() is None:
        print(f"Set {ENV}=s3://bucket/prefix first.", file=sys.stderr)
        return 2
    (pull if argv[0] == "pull" else publish)()
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    sys.exit(main(sys.argv[1:]))
