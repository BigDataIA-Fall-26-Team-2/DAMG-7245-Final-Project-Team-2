"""Polite SEC EDGAR client: declared User-Agent, global rate limit, retries, streamed downloads with SHA-256."""
import hashlib
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from contracts.sec_access import MAX_REQUESTS_PER_SECOND, user_agent

log = logging.getLogger("edgar")
_lock = threading.Lock()
_last = [0.0]


def _throttle():
    with _lock:
        wait = 1.0 / MAX_REQUESTS_PER_SECOND - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def _open(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent(), "Accept-Encoding": "identity"})
    return urllib.request.urlopen(req, timeout=timeout)


def get_bytes(url, retries=6):  # noqa: D401
    for attempt in range(retries):
        _throttle()
        try:
            with _open(url, timeout=30) as r:   # small JSON/index requests: fail fast and retry
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            log.warning("HTTP %s (try %d) %s", e.code, attempt + 1, url)
            time.sleep(2 ** attempt + (5 if e.code in (429, 403) else 0))
        except Exception as e:
            log.warning("%s (try %d) %s", type(e).__name__, attempt + 1, url)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed after {retries} tries: {url}")


def get_json(url):
    return json.loads(get_bytes(url))


def download(url, dest: Path, retries=5):
    """Stream url to dest; return (bytes, sha256). Writes to a .part file first so partial files never look complete."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(retries):
        _throttle()
        try:
            h = hashlib.sha256()
            n = 0
            with _open(url, timeout=300) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
            tmp.replace(dest)
            return n, h.hexdigest()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            time.sleep(2 ** attempt + (5 if e.code == 429 else 0))
        except Exception:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"download failed after {retries} tries: {url}")


def open_file(url, timeout=60):
    """Open one SEC file for streaming, after the rate limit. The caller reads and closes it."""
    _throttle()
    return _open(url, timeout)


def submissions(cik):
    return get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")


def filing_index(cik, accession):
    """Files inside one filing. SEC's index.json fails permanently (HTTP 504) for some filings, so after 3 tries we
    read the ordinary HTML index page of the same filing, which lists the same documents. That page links each file
    under the filer's folder, which can be the depositor's CIK rather than the trust's (Santander 2019-1's 10-Ds link
    under 1383094, the depositor), so any CIK folder with this accession counts. Every filing has at least one file,
    so a page with none is an error, never an empty filing."""
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
    try:
        return json.loads(get_bytes(base + "index.json", retries=3))
    except RuntimeError:
        import re
        html = get_bytes(base + f"{accession}-index.htm", retries=3).decode("utf-8", "ignore")
        names = sorted(set(re.findall(rf'href="/Archives/edgar/data/\d+/{accession.replace("-", "")}/([^"/]+)"', html)))
        if not names:
            raise RuntimeError(f"index.json failed and the HTML index lists no files for {cik}/{accession}")
        log.warning("index.json failed; used HTML index for %s/%s (%d files)", cik, accession, len(names))
        return {"directory": {"item": [{"name": n} for n in names]}, "source": "html-index"}


def archive_url(cik, accession, name):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{name}"
