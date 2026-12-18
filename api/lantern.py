"""Load one published snapshot through the shared evidence contract; never fall back to demo data."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import pyarrow.parquet as pq

from contracts.publication import generation
from contracts.evidence import EvidenceRecord, read_parquet


def evidence_id(record: EvidenceRecord) -> str:
    return f"{record.cik}:{record.report_month}:{record.measure}"


@dataclass
class Snapshot:
    snapshot_id: str
    checked_at: datetime
    records: dict[str, EvidenceRecord]
    published_at: datetime | None = None


def read_snapshot(directory: Path) -> Snapshot:
    return _read_artifacts(directory / "evidence.parquet", directory / "evidence_months.parquet")


def read_s3_snapshot(uri: str) -> Snapshot:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    location = urlsplit(uri)
    prefix = location.path.strip("/")
    if (location.scheme != "s3" or not location.netloc or not prefix
            or location.query or location.fragment or location.username or location.port):
        raise ValueError("RTL_LANTERN_SNAPSHOT_S3 must be an s3://bucket/prefix URI")
    client = boto3.client("s3")

    try:
        folder = generation(client, location.netloc, prefix)
    except (BotoCoreError, ClientError) as exc:
        raise RuntimeError("Unable to load Lantern publication pointer") from exc

    def read(name):
        key = f"{prefix}/{folder}{name}"
        try:
            obj = client.get_object(Bucket=location.netloc, Key=key)
            with closing(obj["Body"]) as body:
                return BytesIO(body.read()), obj.get("LastModified")
        except (BotoCoreError, ClientError) as exc:
            raise RuntimeError(f"Unable to load Lantern snapshot object s3://{location.netloc}/{key}") from exc

    evidence, evidence_uploaded = read("evidence.parquet")
    months, months_uploaded = read("evidence_months.parquet")
    snapshot = _read_artifacts(evidence, months)
    if evidence_uploaded is not None and months_uploaded is not None:
        snapshot.published_at = max(evidence_uploaded, months_uploaded)
    return snapshot


def _read_artifacts(evidence_file, months_file) -> Snapshot:
    records = read_parquet(evidence_file)
    months = pq.read_table(months_file).to_pylist()
    runs = {r.run_id for r in records} | {m["run_id"] for m in months}
    stamps = {r.checked_at for r in records}
    expected = {(m["cik"], m["seq"], m["report_month"]) for m in months}
    if (not records or not months or len(runs) != 1 or not all(runs)
            or len(stamps) != 1 or not all(stamps) or len(expected) != len(months)
            or expected != {(r.cik, r.seq, r.report_month) for r in records}):
        raise ValueError("Lantern evidence and month summary must describe the same publication")
    stamp = datetime.fromisoformat(stamps.pop())
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Lantern checked_at must include a timezone")
    evidence, names, measures = {}, {}, {}
    for r in records:
        if not r.report_month or not r.trust:
            raise ValueError("Lantern record is missing its trust or report month")
        if names.setdefault(r.cik, r.trust) != r.trust:
            raise ValueError("Conflicting trust names for one CIK")
        key = evidence_id(r)
        if key in evidence:
            raise ValueError(f"Duplicate Lantern evidence key: {key}")
        evidence[key] = r
        measures.setdefault((r.cik, r.seq, r.report_month), set()).add(r.measure)
    if any(group != {"late_count", "late_balance", "late_share"} for group in measures.values()):
        raise ValueError("Each trust-month must contain all three shared measures")
    return Snapshot("lantern-" + runs.pop(), stamp, evidence)
