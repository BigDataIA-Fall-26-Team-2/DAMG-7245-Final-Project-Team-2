"""Resolve a single committed S3 evidence generation for both readers."""
from contextlib import closing
import re


def generation(client, bucket, prefix):
    from botocore.exceptions import ClientError
    try:
        response = client.get_object(Bucket=bucket, Key=f"{prefix}/current.txt")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            return ""  # Existing two-file publication before the first migration.
        raise
    with closing(response["Body"]) as body:
        digest = body.read(65).decode("ascii")
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid evidence generation")
    return f"runs/{digest}/"
