from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api.main import app, freshness

client = TestClient(app)
measures_url = "/trusts/1762278/measures"


def test_dashboard_can_select_trust_month_and_follow_evidence():
    trust, = client.get("/trusts").json()
    assert trust["periods"] == ["2022-06", "2022-07"]
    response = client.get(measures_url, params={"period": trust["periods"][-1]})
    assert response.status_code == 200
    payload = response.json()
    assert payload["trust"] == trust
    assert {m["period"] for m in payload["measures"]} == {"2022-07"}
    measure = next(m for m in payload["measures"] if m["measure"] == "late_balance")
    assert measure["reported_value"] == measure["calculated_value"] == "14018770.88"
    assert measure["status"] == "reconciled"
    assert measure["data_origin"] == "saved_notebook_fixture"
    evidence = client.get(f"/evidence/{measure['evidence_id']}").json()
    assert evidence["data_origin"] == measure["data_origin"]
    assert evidence["definition"] and evidence["calculation"]
    report, loans = evidence["sources"]
    assert (report["kind"], report["accession"], report["line"]) == (
        "servicer_report", "000176227822000043", "74e"
    )
    assert report["url"].endswith("/000176227822000043/a2019-1ex991081522.htm")
    assert loans["url"].endswith("/000176227822000041/cart20191.xml")


def test_comparison_and_rate_keeps_unreconciled_inputs_visible():
    items = client.get(measures_url).json()["measures"]
    index = {(item["period"], item["measure"]): item for item in items}
    june, july = (index[(p, "late_balance")]["reported_value"] for p in ("2022-06", "2022-07"))
    assert Decimal(july) - Decimal(june) == Decimal("-415179.38")
    for period, published, computed in [
        ("2022-06", "5.7598", "5.7598"), ("2022-07", "5.9794", "5.9790")
    ]:
        share = index[(period, "late_share_pct")]
        assert (share["reported_value"], share["calculated_value"]) == (published, computed)
        assert share["status"] == "unverified_inputs"
        evidence = client.get(f"/evidence/{share['evidence_id']}").json()
        inputs = [client.get(f"/evidence/{key}").json() for key in evidence["input_evidence_ids"]]
        assert [(m["measure"], m["status"]) for m in inputs] == [
            ("late_balance", "reconciled"), ("pool_balance", "not_reconciled")
        ]
        assert all(m["period"] == period for m in inputs)


@pytest.mark.parametrize("period,published,loan_rate,report_pool,loan_pool", [
    ("2022-06", "5.7598", "5.7598", "250598410.03", "250598893.93"),
    ("2022-07", "5.9794", "5.9790", "234449903.54", "234466608.75"),
])
def test_shares_disclose_both_denominators(period, published, loan_rate, report_pool, loan_pool):
    rows = client.get(measures_url, params={"period": period}).json()["measures"]
    records = {row["measure"]: row for row in rows}
    for key, rate, pool, basis, status, kind, line in [
        ("late_share_pct", loan_rate, loan_pool, "loan_file_ending_balance",
         "unverified_inputs", "loan_file", None),
        ("late_share_report_basis_pct", published, report_pool, "servicer_reported_ending_balance",
         "reconciled", "servicer_report", "5"),
    ]:
        row = records[key]
        assert (row["reported_value"], row["calculated_value"], row["status"]) == (published, rate, status)
        pool_detail = row["denominator"]
        assert (pool_detail["value"], pool_detail["basis"]) == (pool, basis)
        assert pool_detail["reconciliation_status"] == "not_reconciled"
        assert (pool_detail["source"]["kind"], pool_detail["source"]["line"]) == (kind, line)
        detail = client.get(f"/evidence/{row['evidence_id']}").json()
        assert detail["denominator"] == pool_detail
        assert detail["sources"][0]["line"] == "74f"
    assert records["late_balance"]["denominator"] is None


def test_swagger_contract_documents_denominator():
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    denominator = spec["components"]["schemas"]["Denominator"]["properties"]
    assert {"basis", "value", "source", "reconciliation_status"} <= denominator.keys()
    operation = spec["paths"]["/trusts/{trust_id}/measures"]["get"]
    assert "both late-balance share" in operation["summary"]


@pytest.mark.parametrize("path,status", [
    ("/trusts/unknown/measures", 404),
    (measures_url + "?period=2022-08", 404),
    (measures_url + "?period=2022-13", 422),
    (measures_url + "?period=July", 422),
    ("/evidence/unknown", 404),
])
def test_unknown_records_and_invalid_filters(path, status):
    assert client.get(path).status_code == status


def test_freshness_does_not_invent_publication_timestamp():
    health = client.get("/health").json()
    assert health["freshness"] == {
        "status": "snapshot", "published_at": None, "latest_period": "2022-07"
    }
    assert client.get(measures_url).json()["freshness"] == health["freshness"]
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert freshness(now - timedelta(hours=24), now).status == "fresh"
    assert freshness(now - timedelta(hours=24, seconds=1), now).status == "stale"
