"""The S3 pull and publish steps of the daily run on the server (pipeline/s3sync.py, issue #57).

A small in-memory S3 stands in for the real bucket: these tests never call AWS."""
import base64
import hashlib
import io

import pytest

from pipeline import config, rebuild, run, s3sync

BUCKET, PREFIX = "bucket", "final-project"


class FakeS3:
    """The four S3 calls s3sync uses. put_object refuses a body whose SHA-256 is not the one sent, as S3 does."""

    def __init__(self):
        self.objects, self.puts = {}, []

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        fake = self

        class Pages:
            def paginate(self, Bucket, Prefix):
                assert Bucket == BUCKET
                keys = sorted(k for k in fake.objects if k.startswith(Prefix))
                for i in range(0, len(keys), 3):            # small pages, so paging is exercised
                    yield {"Contents": [{"Key": k, "ETag": fake.objects[k][2], "Size": len(fake.objects[k][0])}
                                        for k in keys[i:i + 3]]}
        return Pages()

    def head_object(self, Bucket, Key):
        return {"ETag": self.objects[Key][2]}

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        data, meta, etag = self.objects[Key]
        return {"Body": io.BytesIO(data), "Metadata": dict(meta), "ETag": etag}

    def put_object(self, Bucket, Key, Body, Metadata, ChecksumSHA256):
        data = Body.read()
        if base64.b64encode(hashlib.sha256(data).digest()).decode() != ChecksumSHA256:
            raise ValueError("BadDigest: the body does not match its SHA-256")
        self.store(Key, data, Metadata)
        self.puts.append(Key[len(PREFIX) + 1:])
        return {"ETag": self.objects[Key][2]}

    def store(self, key, data, meta=None):
        self.objects[key] = (data, dict(meta or {}), '"%s"' % hashlib.md5(data).hexdigest())


COPIED = {
    "state/cohort.csv": "cik,name\n111,Trust 111\n",
    "state/manifest.jsonl": '{"cik": "111", "seq": 1}\n',
    "state/plan_full_111.json": "[]",
    "state/rebuild/months.jsonl": '{"status": "PASS"}\n',
    "state/rebuild/checks/111_001.json": "{}",
    "state/evidence/runs.jsonl": "{}\n",
    "state/daily/seen_filings.json": "{}",
    "raw/ex102_zst/cik=111/seq=001.xml.zst": "zst",
    "raw/111/0000000111-19-000001/ex991.htm": "<html>report</html>",
    "curated/loan_month_v2/cik=111/seq=001.parquet": "parquet",
    "curated/evidence/evidence.parquet": "evidence run 1",
    "curated/evidence/evidence_months.parquet": "months run 1",
}
NOT_COPIED = {
    "state/run.log": "log",
    "state/plan_loss_999.json": "prototype",
    "state/rebuild/rebuild.log": "log",
    "raw/222/0000000222-19-000001/ex991.htm": "not a cohort trust",
    "raw/gold/111_001_ex102.xml": "gold test file",
    "raw/_rebuild_tmp/111_002.xml": "scratch",
    "curated/metrics_pool.parquet": "prototype",
    "curated/loan_month_v2_replaced/cik=111/seq=001.0000000111-19-000002.parquet": "older version",
}


def write(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(text.encode())        # the same bytes on Windows and Linux


def use(monkeypatch, root):
    """Point the pipeline at another data folder (another machine)."""
    monkeypatch.setattr(config, "DATA", root)
    monkeypatch.setattr(config, "STATE", root / "state")
    monkeypatch.setattr(config, "RAW", root / "raw")


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    monkeypatch.setenv(s3sync.ENV, f"s3://{BUCKET}/{PREFIX}/")
    root = tmp_path / "laptop" / "data"
    write(root, {**COPIED, **NOT_COPIED})
    use(monkeypatch, root)
    return root


def test_target_reads_the_bucket_and_prefix(monkeypatch):
    monkeypatch.delenv(s3sync.ENV, raising=False)
    assert s3sync.target() is None
    monkeypatch.setenv(s3sync.ENV, "s3://bucket/final-project/")
    assert s3sync.target() == ("bucket", "final-project")
    for bad in ("s3://bucket", "https://bucket/final-project", "s3:///final-project", "bucket/final-project"):
        monkeypatch.setenv(s3sync.ENV, bad)
        with pytest.raises(ValueError):
            s3sync.target()


def test_publish_uploads_only_the_pipeline_files_with_the_evidence_last(laptop):
    s3 = FakeS3()
    assert s3sync.publish(s3) == {"uploaded": len(COPIED), "unchanged": 0}
    assert set(s3.puts[:-3]) == set(COPIED) - set(s3sync.EVIDENCE)
    assert s3.puts[-1] == "curated/evidence/current.txt"
    folder = s3sync.generation(s3, BUCKET, f"{PREFIX}/curated/evidence")
    for rel, text in COPIED.items():
        if rel in s3sync.EVIDENCE:
            rel = "curated/evidence/" + folder + rel.split("/")[-1]
        data, meta, _ = s3.objects[f"{PREFIX}/{rel}"]
        assert data == text.encode() and meta["sha256"] == hashlib.sha256(data).hexdigest()


def test_publish_uploads_only_what_changed_and_both_evidence_files_together(laptop):
    s3 = FakeS3()
    s3sync.publish(s3)
    s3.puts.clear()
    assert s3sync.publish(s3) == {"uploaded": 0, "unchanged": len(COPIED)}

    with open(laptop / "state/manifest.jsonl", "a", encoding="utf-8") as f:
        f.write('{"cik": "111", "seq": 2}\n')
    (laptop / "curated/evidence/evidence.parquet").write_text("evidence run 2", encoding="utf-8")
    s3sync.publish(s3)
    assert [key.split("/")[-1] for key in s3.puts] == [
        "manifest.jsonl", "evidence.parquet", "evidence_months.parquet", "current.txt"]

    # Rewritten with the same bytes (a new time, same SHA-256): nothing to upload.
    s3.puts.clear()
    (laptop / "state/cohort.csv").write_bytes(COPIED["state/cohort.csv"].encode())
    assert s3sync.publish(s3)["uploaded"] == 0 and s3.puts == []


def test_a_new_machine_pulls_the_state_then_the_cohort_reports_and_data(laptop, tmp_path, monkeypatch):
    s3 = FakeS3()
    s3sync.publish(s3)
    s3.store(f"{PREFIX}/raw/222/0000000222-19-000001/ex991.htm", b"not a cohort trust")
    s3.store(f"{PREFIX}/state/run.log", b"another machine's log")

    server = tmp_path / "server" / "data"
    use(monkeypatch, server)
    assert s3sync.pull(s3) == {"downloaded": len(COPIED), "kept": 0}
    got = {p.relative_to(server).as_posix() for p in server.rglob("*") if p.is_file()}
    assert got == set(COPIED) | {"state/s3_sync.json"}
    for rel, text in COPIED.items():
        assert (server / rel).read_text(encoding="utf-8") == text

    assert s3sync.pull(s3) == {"downloaded": 0, "kept": len(COPIED)}
    assert s3sync.publish(s3)["uploaded"] == 0          # what was just downloaded is not uploaded back


def test_pull_keeps_a_change_not_yet_published_but_takes_a_newer_copy_from_s3(laptop, tmp_path, monkeypatch):
    s3 = FakeS3()
    s3sync.publish(s3)
    server = tmp_path / "server" / "data"
    use(monkeypatch, server)
    s3sync.pull(s3)

    # A run on the server changed the manifest, then failed, so nothing was published.
    (server / "state/manifest.jsonl").write_text("changed by a run that failed\n", encoding="utf-8")
    # Meanwhile another machine published a new evidence pair.
    use(monkeypatch, laptop)
    (laptop / "curated/evidence/evidence.parquet").write_text("evidence run 2", encoding="utf-8")
    (laptop / "curated/evidence/evidence_months.parquet").write_text("months run 2", encoding="utf-8")
    s3sync.publish(s3)

    use(monkeypatch, server)
    assert s3sync.pull(s3) == {"downloaded": 2, "kept": len(COPIED) - 2}
    assert (server / "state/manifest.jsonl").read_text(encoding="utf-8") == "changed by a run that failed\n"
    assert (server / "curated/evidence/evidence.parquet").read_text(encoding="utf-8") == "evidence run 2"


def test_pull_refuses_a_file_that_does_not_match_its_sha256(laptop, tmp_path, monkeypatch):
    s3 = FakeS3()
    s3sync.publish(s3)
    key = f"{PREFIX}/state/manifest.jsonl"
    s3.store(key, b"damaged", s3.objects[key][1])        # the uploaded SHA-256 no longer fits the bytes
    server = tmp_path / "server" / "data"
    use(monkeypatch, server)
    with pytest.raises(RuntimeError, match="SHA-256"):
        s3sync.pull(s3)
    assert not (server / "state/manifest.jsonl").exists()
    assert not (server / "state/manifest.jsonl.part").exists()


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(s3sync, "pull", lambda: seen.append("pull"))
    monkeypatch.setattr(s3sync, "publish", lambda: seen.append("publish"))
    return seen


def daily(ok, seen):
    def step():
        seen.append("daily")
        return {"ok": ok}
    return step


def test_daily_on_the_server_publishes_only_after_a_run_with_no_problem(calls, monkeypatch):
    monkeypatch.setenv(s3sync.ENV, "s3://bucket/final-project")
    monkeypatch.setitem(run.EXTRA, "daily", daily(True, calls))
    assert run.main(["daily"]) == 0 and calls == ["pull", "daily", "publish"]

    calls.clear()
    monkeypatch.setitem(run.EXTRA, "daily", daily(False, calls))
    assert run.main(["daily"]) == 1 and calls == ["pull", "daily"]


def test_daily_on_the_server_stops_when_the_pull_fails(calls, monkeypatch):
    monkeypatch.setenv(s3sync.ENV, "s3://bucket/final-project")
    monkeypatch.setitem(run.EXTRA, "daily", daily(True, calls))

    def broken():
        raise RuntimeError("S3 unreachable")
    monkeypatch.setattr(s3sync, "pull", broken)
    assert run.main(["daily"]) == 1 and calls == []


def test_daily_on_a_laptop_does_not_touch_s3(calls, monkeypatch):
    monkeypatch.delenv(s3sync.ENV, raising=False)
    monkeypatch.setitem(run.EXTRA, "daily", daily(True, calls))
    assert run.main(["daily"]) == 0 and calls == ["daily"]


def test_a_loan_file_stored_on_another_machine_is_found_in_this_machines_store(tmp_path, monkeypatch):
    monkeypatch.setattr(rebuild, "STORE", tmp_path / "ex102_zst")
    m = {"cik": "111", "seq": 1}
    record = {"stored_at": r"C:\Users\someone\data\raw\ex102_zst\cik=111\seq=001.xml.zst"}
    assert rebuild._stored(record, m) is None
    here = rebuild.store_path(m)
    here.parent.mkdir(parents=True)
    here.write_bytes(b"zst")
    assert rebuild._stored(record, m) == here


@pytest.mark.parametrize("failed", ["evidence.parquet", "evidence_months.parquet", "current.txt"])
def test_failed_publication_keeps_previous_pair_until_retry(laptop, tmp_path, monkeypatch, failed):
    import boto3
    from api import lantern

    s3 = FakeS3()
    monkeypatch.setattr(boto3, "client", lambda service: s3)
    monkeypatch.setattr(lantern, "_read_artifacts", lambda a, b: (a.read(), b.read()))
    uri = f"s3://{BUCKET}/{PREFIX}/curated/evidence"
    s3sync.publish(s3)
    before = lantern.read_s3_snapshot(uri)
    for rel in s3sync.EVIDENCE:
        (laptop / rel).write_bytes(COPIED[rel].replace("1", "2").encode())
    put = s3.put_object

    def fail(**kwargs):
        if kwargs["Key"].endswith("/" + failed):
            raise IOError("interrupted")
        return put(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(s3, "put_object", fail)
        with pytest.raises(IOError, match="interrupted"):
            s3sync.publish(s3)
    assert lantern.read_s3_snapshot(uri) == before == (b"evidence run 1", b"months run 1")
    with monkeypatch.context() as patch:
        use(patch, tmp_path / "reader")
        s3sync.pull(s3)
        assert tuple((config.DATA / rel).read_bytes() for rel in s3sync.EVIDENCE) == before
    s3sync.publish(s3)
    assert lantern.read_s3_snapshot(uri) == (b"evidence run 2", b"months run 2")


def test_missing_partner_stops_before_writes(laptop):
    s3 = FakeS3()
    (laptop / s3sync.EVIDENCE[1]).unlink()
    with pytest.raises(ValueError, match="Incomplete evidence pair"):
        s3sync.publish(s3)
    assert not s3.puts
