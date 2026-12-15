"""Cache the exact SEC exhibit used by the evidence record."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from pipeline.config import MAX_REQUESTS_PER_SECOND, USER_AGENT

PREFIX = "final-project/report-preview-cache"
TTL = timedelta(days=90)
MAX_BYTES = 5 * 1024 * 1024
log = logging.getLogger(__name__)


class PreviewUnavailable(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@contextmanager
def _lock(name):
    directory = Path(os.getenv("RTL_REPORT_LOCK_DIR") or Path(tempfile.gettempdir()) / f"rtl-reports-{os.getuid()}")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / name).open("a+b") as handle:
        deadline = time.monotonic() + 25
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise PreviewUnavailable("Timed out waiting for the filing")
                time.sleep(0.05)
        yield handle


def _download(url):
    with _lock("edgar-rate") as clock:
        clock.seek(0)
        last = float(clock.read() or b"0")
        now = time.time()
        time.sleep(max(0, min(1 / MAX_REQUESTS_PER_SECOND, last + 1 / MAX_REQUESTS_PER_SECOND - now)))
        clock.seek(0)
        clock.truncate()
        clock.write(str(time.time()).encode())
        clock.flush()
    request = Request(url, headers={"User-Agent": os.getenv("RTL_SEC_USER_AGENT") or USER_AGENT,
                                    "Accept-Encoding": "identity"})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        data = response.read(MAX_BYTES + 1)
    _html(data)
    return data


def _html(data):
    if len(data) > MAX_BYTES:
        raise PreviewUnavailable("Filing exceeds the preview size limit")
    html = data.decode("utf-8", errors="replace")
    wrapper = re.search(r"<TEXT>\s*(.*?)\s*</TEXT>", html, re.I | re.S)
    if wrapper:
        html = wrapper.group(1)
    if not re.search(r"<html\b", html, re.I):
        raise PreviewUnavailable("Filing did not contain an HTML exhibit")
    return html


def load_report(bucket, cik, accession, url):
    parts = urlsplit(url)
    archive_path = f"/Archives/edgar/data/{cik}/{accession}/"
    if (parts.scheme != "https" or parts.netloc != "www.sec.gov" or parts.query or parts.fragment
            or not parts.path.startswith(archive_path)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.html?", parts.path[len(archive_path):], re.I)):
        raise PreviewUnavailable("No supported SEC exhibit URL")
    filename = parts.path[len(archive_path):]
    key = f"{PREFIX}/{cik}/{accession}/{filename}"
    client = boto3.client("s3", config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2}))

    try:
        with _lock(sha256(f"{bucket}/{key}".encode()).hexdigest()) as state:
            try:
                cached = client.get_object(Bucket=bucket, Key=key)
            except ClientError as exc:
                if exc.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                    raise
                cached = None
            if cached is not None:
                with closing(cached["Body"]) as body:
                    if datetime.now(timezone.utc) - cached["LastModified"] < TTL:
                        return _html(body.read(MAX_BYTES + 1))
            state.seek(0)
            if time.time() - float(state.read() or b"0") < 30:
                raise PreviewUnavailable("Filing temporarily unavailable. Try again shortly.")
            # Record an attempt before calling SEC so waiters also share a failed attempt.
            state.seek(0)
            state.truncate()
            state.write(str(time.time()).encode())
            state.flush()
            data = _download(url)
            condition = {"IfMatch": cached["ETag"]} if cached else {"IfNoneMatch": "*"}
            try:
                client.put_object(Bucket=bucket, Key=key, Body=data, ContentType="application/octet-stream", **condition)
            except ClientError as exc:
                if exc.response["Error"]["Code"] not in (
                    "PreconditionFailed", "412", "ConditionalRequestConflict", "409", "NoSuchKey", "404"
                ):
                    raise
                try:
                    winner = client.get_object(Bucket=bucket, Key=key)
                except ClientError as missing:
                    if missing.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                        raise
                    client.put_object(Bucket=bucket, Key=key, Body=data,
                                      ContentType="application/octet-stream", IfNoneMatch="*")
                else:
                    with closing(winner["Body"]) as body:
                        return _html(body.read(MAX_BYTES + 1))
            return _html(data)
    except (OSError, BotoCoreError, ClientError) as exc:
        log.warning("Filing preview unavailable for %s: %s", key, exc)
        raise PreviewUnavailable("The filing could not be retrieved right now") from exc
