"""Bounded, read-only loan tape queries against the published Athena table."""
import csv
from contextlib import contextmanager
from datetime import date, timedelta
from io import StringIO
from itertools import chain
import logging
import os
import re
from threading import BoundedSemaphore
from time import monotonic, sleep

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .auth import require_session

router = APIRouter(prefix="/dashboard/trusts", tags=["Loan tape"])
slots = BoundedSemaphore(1)
log = logging.getLogger(__name__)
EXPORT_LIMIT = 150_000
PREVIEW_LIMIT = 60
FIELDS = (
    "asset_number", "movement", "late_transition", "prior_days_late", "days_late", "prior_ending_balance", "ending_balance",
    "balance_change", "prior_zero_balance_code", "zero_balance_code", "amount_paid", "principal_charged_off",
)


def previous_period(period):
    return (date.fromisoformat(period + "-01") - timedelta(days=1)).strftime("%Y-%m")


def source_filter(record):
    if record is None:
        return "1 = 0"
    cik = record.cik
    accession = (record.loan_accession or "").replace("-", "")
    if not re.fullmatch(r"[0-9]{1,10}", cik) or not re.fullmatch(r"[0-9]{18}", accession) or record.seq < 1:
        raise HTTPException(409, "The publication does not identify a usable loan filing for this month.")
    return f"cik = '{cik}' AND CAST(seq AS INTEGER) = {record.seq} AND replace(loan_accession, '-', '') = '{accession}'"


def tape_sql(table, current, prior, limit):
    # Use the accession pinned by the evidence snapshot, including any selected amendment.
    def side(record):
        predicate = source_filter(record) if record else f"cik = '{current.cik}' AND 1 = 0"
        return f"""SELECT assetNumber AS asset_number, count(*) AS records,
            max(currentDelinquencyStatus) AS days_late,
            max(reportingPeriodActualEndBalanceAmount) AS ending_balance,
            max(zeroBalanceCode) AS zero_balance_code, max(totalActualAmountPaid) AS amount_paid,
            max(chargedoffPrincipalAmount) AS principal_charged_off
          FROM {table} WHERE {predicate} GROUP BY assetNumber"""

    return f"""WITH current_month AS ({side(current)}), prior_month AS ({side(prior)}),
      changes AS (
        SELECT coalesce(c.asset_number, p.asset_number) AS asset_number,
          CASE WHEN {'false' if prior else 'true'} THEN 'Baseline unavailable'
               WHEN c.records IS NULL THEN 'Absent from selected filing'
               WHEN p.records IS NULL THEN 'Newly observed'
               WHEN c.zero_balance_code IS NOT NULL AND p.zero_balance_code IS NULL THEN 'Zero-balance code appeared'
               WHEN c.zero_balance_code IS NOT NULL AND p.zero_balance_code IS NOT NULL THEN 'Closed in both months'
               WHEN c.days_late IS NULL OR p.days_late IS NULL THEN 'Days late unavailable'
               WHEN c.days_late > p.days_late THEN 'More days late'
               WHEN c.days_late < p.days_late THEN 'Fewer days late'
               ELSE 'Same days late' END AS movement,
          CASE WHEN {'false' if prior else 'true'} THEN 'Baseline unavailable'
               WHEN p.days_late > 30 AND p.zero_balance_code IS NULL
                    AND (c.records IS NULL OR c.zero_balance_code IS NOT NULL) THEN 'Left pool'
               WHEN p.days_late > 30 AND p.zero_balance_code IS NULL
                    AND c.days_late <= 30 AND c.zero_balance_code IS NULL THEN 'Caught up'
               WHEN c.days_late > 30 AND c.zero_balance_code IS NULL
                    AND (p.records IS NULL OR p.zero_balance_code IS NOT NULL OR p.days_late <= 30) THEN 'Became late'
               WHEN (c.records IS NOT NULL AND c.zero_balance_code IS NULL AND c.days_late IS NULL)
                 OR (p.records IS NOT NULL AND p.zero_balance_code IS NULL AND p.days_late IS NULL)
                    THEN 'Late status unavailable'
               ELSE 'No late-status change' END AS late_transition,
          p.days_late AS prior_days_late, c.days_late, p.ending_balance AS prior_ending_balance,
          c.ending_balance, c.ending_balance - p.ending_balance AS balance_change,
          p.zero_balance_code AS prior_zero_balance_code, c.zero_balance_code,
          c.amount_paid, c.principal_charged_off,
          coalesce(c.records, 0) AS current_count, coalesce(p.records, 0) AS prior_count
        FROM current_month c FULL OUTER JOIN prior_month p ON c.asset_number = p.asset_number
      )
      SELECT {', '.join(FIELDS)},
        count(*) OVER () AS total_rows,
        sum(current_count) OVER () AS current_rows,
        sum(prior_count) OVER () AS prior_rows,
        max(CASE WHEN asset_number IS NULL OR trim(asset_number) = '' OR current_count > 1 OR prior_count > 1
                 THEN 1 ELSE 0 END) OVER () AS invalid_ids,
        sum(CASE WHEN late_transition = 'Became late' THEN 1 ELSE 0 END) OVER () AS became_late,
        sum(CASE WHEN late_transition = 'Caught up' THEN 1 ELSE 0 END) OVER () AS caught_up,
        sum(CASE WHEN late_transition = 'Left pool' THEN 1 ELSE 0 END) OVER () AS left_pool,
        sum(CASE WHEN late_transition IN ('Caught up', 'Left pool') THEN 1 ELSE 0 END) OVER () AS stopped_being_late,
        sum(CASE WHEN movement = 'More days late' THEN 1 ELSE 0 END) OVER () AS more_days_late,
        sum(CASE WHEN movement = 'Fewer days late' THEN 1 ELSE 0 END) OVER () AS fewer_days_late,
        sum(CASE WHEN movement = 'Newly observed' THEN 1 ELSE 0 END) OVER () AS newly_observed,
        sum(CASE WHEN movement = 'Absent from selected filing' THEN 1 ELSE 0 END) OVER () AS absent
      FROM changes
      ORDER BY CASE WHEN late_transition IN ('Became late', 'Caught up', 'Left pool') THEN 0
                    WHEN movement IN ('Same days late', 'Baseline unavailable', 'Closed in both months') THEN 2
                    ELSE 1 END, asset_number
      LIMIT {limit}"""


@contextmanager
def query_rows(sql, database, workgroup):
    client = boto3.client("athena", config=Config(connect_timeout=4, read_timeout=8, retries={"total_max_attempts": 2}))
    deadline = monotonic() + 30
    query_id = client.start_query_execution(
        QueryString=sql, WorkGroup=workgroup, QueryExecutionContext={"Database": database},
    )["QueryExecutionId"]
    while True:
        status = client.get_query_execution(QueryExecutionId=query_id)["QueryExecution"]["Status"]
        if status["State"] == "SUCCEEDED":
            break
        if status["State"] in {"FAILED", "CANCELLED"}:
            log.warning("Loan tape Athena query %s: %s", query_id, status.get("StateChangeReason"))
            raise HTTPException(502, "The loan tape query could not be completed.")
        if monotonic() >= deadline:
            client.stop_query_execution(QueryExecutionId=query_id)
            raise HTTPException(504, "The loan tape query timed out. Try again shortly.")
        sleep(0.5)

    paginator = client.get_paginator("get_query_results")
    def check_deadline():
        if monotonic() >= deadline:
            raise HTTPException(504, "The loan tape results timed out. Try again shortly.")

    def rows():
        first = True
        pages = iter(paginator.paginate(QueryExecutionId=query_id, PaginationConfig={"PageSize": 1000}))
        while True:
            check_deadline()
            page = next(pages, None)
            check_deadline()
            if page is None:
                break
            result = page["ResultSet"]
            headers = [column["Name"] for column in result["ResultSetMetadata"]["ColumnInfo"]]
            for row in result["Rows"]:
                check_deadline()
                if first:
                    first = False
                    continue
                data = row["Data"]
                yield {name: data[i].get("VarCharValue") if i < len(data) else None
                       for i, name in enumerate(headers)}
    yield rows()


def export_cell(value):
    text = "" if value is None else str(value)
    if re.match(r"^\s*[=+@-]", text) and not re.fullmatch(r"-\d+(\.\d+)?", text):
        return "'" + text
    return text


def load_tape(request, cik, period, csv_export):
    state = request.app.state
    if cik not in state.trusts or period not in state.trusts[cik].periods:
        raise HTTPException(404, "No published evidence for that trust and month.")
    current = state.snapshot.records.get(f"{cik}:{period}:late_count")
    if not current or not current.loan_accession or current.reason_code == "PERIOD_MISMATCH":
        raise HTTPException(409, "The selected month has no verified filing-period match for its loan tape.")
    prior_period = previous_period(period)
    prior = state.snapshot.records.get(f"{cik}:{prior_period}:late_count")
    if prior and (not prior.loan_accession or prior.reason_code == "PERIOD_MISMATCH"):
        prior = None
    database = os.getenv("RTL_ATHENA_DATABASE")
    workgroup = os.getenv("RTL_ATHENA_WORKGROUP")
    if not database or not workgroup or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", database):
        raise HTTPException(503, "Loan-level access is not configured on this server.")
    limit = EXPORT_LIMIT if csv_export else PREVIEW_LIMIT
    sql = tape_sql(f'"{database}"."loan_month_v2"', current, prior, limit)
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "A loan tape request is already running. Try again shortly.")
    try:
        with query_rows(sql, database, workgroup) as results:
            first = next(results, None)
            if first is None or not int(first["current_rows"]):
                raise HTTPException(409, "No loan rows match the selected publication.")
            if prior and not int(first["prior_rows"]):
                raise HTTPException(409, "The prior filing is listed but its loan rows are unavailable.")
            if int(first["invalid_ids"]):
                raise HTTPException(409, "The loan files contain missing or repeated asset IDs. A reliable tape cannot be produced.")
            total = int(first["total_rows"])
            rows = chain((first,), results)
            if csv_export:
                if total > EXPORT_LIMIT:
                    raise HTTPException(413, "The loan tape exceeds the configured export limit.")
                output = StringIO(newline="")
                writer = csv.writer(output)
                writer.writerow(("trust_id", "selected_month", "prior_month", "snapshot_id", *FIELDS))
                written = 0
                for row in rows:
                    values = [row[key] for key in FIELDS]
                    writer.writerow([cik, period, prior_period if prior else "", state.snapshot.snapshot_id,
                                     *[str(value) if key == "asset_number" else export_cell(value)
                                       for key, value in zip(FIELDS, values)]])
                    written += 1
                if written != total:
                    raise HTTPException(502, "Athena returned an incomplete loan tape. Retry the export.")
                return Response(output.getvalue(), media_type="text/csv", headers={
                    "Content-Disposition": f'attachment; filename="loan-tape-{cik}-{period}.csv"',
                    "Cache-Control": "private, no-store",
                })
            return {
                "period": period, "prior_period": prior_period if prior else None, "total_rows": total,
                "counts": {key: int(first[key]) for key in ("current_rows", "prior_rows", "more_days_late",
                                                           "fewer_days_late", "newly_observed", "absent",
                                                           "became_late", "caught_up", "left_pool", "stopped_being_late")},
                "rows": [{key: row[key] for key in FIELDS} for row in rows],
            }
    except (BotoCoreError, ClientError) as exc:
        log.warning("Loan tape Athena access failed: %s", exc)
        raise HTTPException(503, "Loan-level data is temporarily unavailable.") from exc
    finally:
        slots.release()


def loan_session(session=Depends(require_session)):
    if session is None:
        raise HTTPException(401, "Sign in to access the loan tape.")
    return session


@router.get("/{cik}/loan-tape")
def preview(cik: str, period: str, request: Request, _session=Depends(loan_session)):
    return load_tape(request, cik, period, csv_export=False)


@router.get("/{cik}/loan-tape.csv", response_class=Response)
def export(cik: str, period: str, request: Request, _session=Depends(loan_session)):
    return load_tape(request, cik, period, csv_export=True)
