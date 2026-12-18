from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import subprocess
import sys
from threading import Barrier
import time

from botocore.exceptions import ClientError
import pytest

pytest.importorskip("fcntl", reason="Filing cache uses Unix file locks; server deployment is Linux")

from api import filing_cache

CIK = "1763799"
ACCESSION = "000176379919000037"
URL = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{ACCESSION}/report.htm"
HTML = b"<html><body>Ally report</body></html>"


class MemoryS3:
    data = None
    age = 0
    writes = 0

    def get_object(self, **kwargs):
        if self.data is None:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": BytesIO(self.data), "LastModified": datetime.now(timezone.utc) - timedelta(days=self.age),
                "ETag": '"prior"'}

    def put_object(self, **kwargs):
        if self.data is None:
            assert kwargs["IfNoneMatch"] == "*"
        else:
            assert kwargs["IfMatch"] == '"prior"'
        assert kwargs["Key"] == f"final-project/report-preview-cache/{CIK}/{ACCESSION}/report.htm"
        self.data = kwargs["Body"]
        self.age = 0
        self.writes += 1


@pytest.fixture
def cache(monkeypatch, tmp_path):
    s3 = MemoryS3()
    monkeypatch.setenv("RTL_REPORT_LOCK_DIR", str(tmp_path))
    monkeypatch.setattr(filing_cache.boto3, "client", lambda *args, **kwargs: s3)
    return s3


def test_one_download_for_concurrent_clicks(cache, monkeypatch):
    downloads = []
    ready = Barrier(6)

    def download(url):
        downloads.append(url)
        time.sleep(0.05)
        return HTML

    def click(_):
        ready.wait(timeout=3)
        return filing_cache.load_report("bucket", CIK, ACCESSION, URL)

    monkeypatch.setattr(filing_cache, "_download", download)
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(click, range(6))) == [HTML.decode()] * 6
    assert downloads == [URL]
    assert cache.writes == 1


def test_refreshes_stale_object(cache, monkeypatch):
    cache.data = b"<html>Old</html>"
    cache.age = 90
    monkeypatch.setattr(filing_cache, "_download", lambda url: HTML)
    assert filing_cache.load_report("bucket", CIK, ACCESSION, URL) == HTML.decode()
    assert cache.writes == 1


def test_failed_download_is_shared_and_other_hosts_are_rejected(cache, monkeypatch):
    downloads = []

    def fail(url):
        downloads.append(url)
        raise OSError("unavailable")

    monkeypatch.setattr(filing_cache, "_download", fail)
    for url in [URL.replace("www.sec.gov", "example.com"), URL, URL]:
        with pytest.raises(filing_cache.PreviewUnavailable):
            filing_cache.load_report("bucket", CIK, ACCESSION, url)
    assert downloads == [URL]
    assert cache.writes == 0


def test_refresh_reuses_download_if_s3_expires_object_during_put(cache, monkeypatch):
    cache.data = b"<html>Old</html>"
    cache.age = 91
    uploads = []
    downloads = []
    put = cache.put_object

    def expire_during_first_write(**kwargs):
        uploads.append(kwargs)
        if len(uploads) == 1:
            cache.data = None
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        return put(**kwargs)

    def download(url):
        downloads.append(url)
        return HTML

    monkeypatch.setattr(cache, "put_object", expire_during_first_write)
    monkeypatch.setattr(filing_cache, "_download", download)
    assert filing_cache.load_report("bucket", CIK, ACCESSION, URL) == HTML.decode()
    assert downloads == [URL]
    assert uploads[1]["IfNoneMatch"] == "*"
    assert cache.writes == 1


def test_preview_import_does_not_initialize_pipeline_storage():
    code = """
import sys
from pathlib import Path
from unittest.mock import patch

with patch.object(Path, "mkdir", side_effect=PermissionError("immutable API image")):
    from api import filing_cache

assert "pipeline.config" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], check=True)
