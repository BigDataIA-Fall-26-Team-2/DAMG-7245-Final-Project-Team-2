"""Unit tests for the no-LLM core. Run:  .conda-env/python.exe -m pytest -q tests"""
import time
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from pipeline import certs, config, edgar, parse, reconcile

FIX = Path(__file__).parent / "fixtures"


def test_parse_sec_sample(tmp_path):
    out = tmp_path / "s.parquet"
    rows, fields = parse.parse_ex102(FIX / "sec_sample_autoloan.xml", out, {"cik": "0", "seq": "1"})
    t = pq.read_table(out)
    assert rows == 1 and t.num_rows == 1
    assert "obligorCreditScore" in t.column_names and str(t.schema.field("obligorCreditScore").type) == "decimal128(20, 8)"
    assert t.column("cik")[0].as_py() == "0"


def test_parse_writes_atomically(tmp_path):
    out = tmp_path / "s.parquet"
    parse.parse_ex102(FIX / "sec_sample_autoloan.xml", out)
    assert out.exists() and not out.with_suffix(".parquet.part").exists()


def test_certificate_numbers_and_labels():
    text = certs.to_text((FIX / "sdart2019-1_m06_ex991.htm").read_text(encoding="utf-8", errors="ignore"))
    nums = certs.numbers(text)
    assert 936839342.45 in nums           # end-of-period pool balance
    assert 47849.0 in nums                # number of receivables
    lab = certs.labeled(text)
    assert lab["cnl_pct"] == pytest.approx(0.55)   # cumulative net loss ratio
    assert lab["dq60_pct"] == pytest.approx(2.91)  # 60+ day delinquency percentage


@pytest.mark.parametrize("value,nums,expected", [
    (936839342.45, [936839342.45], "EXACT"),
    (284400814.22, [284400813.0], "ROUNDED"),       # AmeriCredit-style whole-dollar certificate
    (209218824.32, [209222708.43], "CLOSE"),        # CarMax-style small gap: reported, not passed
    (100.0, [5000.0], "NOT_FOUND"),
    (0.0, [0.0], "ZERO"),                           # $0 on both sides: a verified zero
    (0.0, [1.0], "NOT_FOUND"),                      # our $0 against a non-zero number is a mismatch (PR #30 review)
    (0.0, [], "NOT_FOUND"),                         # nothing to compare with
    (-5.0, [5000.0], "NOT_FOUND"),                  # a negative total must not look CLOSE
])
def test_classify(value, nums, expected):
    assert reconcile.classify(value, nums)[0] == expected


def test_reconcile_gate_needs_end_balance():
    totals = {k: 0.0 for k in reconcile.CORE}
    totals.update(begin_balance=10.0, loans_with_balance=3.0, dq31_60=2.0, end_balance=999999.0)
    passed, reason, _, _ = reconcile.reconcile(totals, [10.0, 3.0, 2.0])
    assert not passed and "end balance" in reason


def test_reconcile_gate_passes():
    totals = {k: 0.0 for k in reconcile.CORE}
    totals.update(end_balance=500000.0, begin_balance=600000.0, loans_with_balance=40.0, dq31_60=1234.56,
                  dq61_90=789.01)
    text = "Beginning Pool Balance 600,000.00 Ending Pool Balance 500,000.00 31-60 1,234.56 61-90 789.01 Loans 40"
    passed, _, items, _ = reconcile.reconcile(totals, certs.number_spans(text), text)
    assert passed and all(i["status"] == "EXACT" for i in items if i["loan_file"])
    assert all(i["status"] == "NOT_FOUND" for i in items if not i["loan_file"])   # no 0 is printed in this text
    end = next(i for i in items if i["item"] == "end_balance")
    assert "Ending Pool Balance" in end["evidence"] and end["occurrences"] == 1


def test_gate_rejects_coincidental_note_balance():
    """Codex counterexample: our wrong end balance equals the original note balance printed elsewhere."""
    totals = {k: 0.0 for k in reconcile.CORE}
    totals.update(end_balance=1000000.0, begin_balance=1100000.0, dq31_60=5000.0, dq61_90=0.0)
    text = "Original Note Balance 1,000,000.00 Ending Pool Balance 900,000.00 Beginning 950,000.00 31-60 5,000.00"
    passed, reason, _, _ = reconcile.reconcile(totals, certs.number_spans(text), text)
    assert not passed and "beginning" in reason.lower()


def test_gate_ignores_zeros_and_counts():
    """Codex counterexample: many zero totals and small counts must not add up to a pass."""
    totals = {k: 0.0 for k in reconcile.CORE}
    totals.update(end_balance=500000.0, begin_balance=600000.0, dq31_60_n=3.0, dq61_90_n=1.0)
    text = "Beginning 600,000.00 Ending 500,000.00 0 0 0 3 1 0.00"
    passed, reason, _, _ = reconcile.reconcile(totals, certs.number_spans(text), text)
    assert not passed and "dollar totals" in reason


def test_gate_rejects_wrong_period():
    totals = {k: 0.0 for k in reconcile.CORE}
    totals.update(end_balance=500000.0, begin_balance=600000.0, dq31_60=1.5, dq61_90=2.5, period_end="02-28-2019")
    text = "600,000.00 500,000.00 1.50 2.50"
    ok = reconcile.period_matches(totals, "2019-03-31")
    passed, reason, _, _ = reconcile.reconcile(totals, certs.number_spans(text), text, period_ok=ok)
    assert ok is False and not passed and "period" in reason
    assert reconcile.period_matches(totals, "2019-02-28") is True


def test_rate_limit_spacing():
    edgar._last[0] = 0.0
    t0 = time.monotonic()
    for _ in range(4):
        edgar._throttle()
    assert time.monotonic() - t0 >= 3 / config.MAX_REQUESTS_PER_SECOND - 0.01


def test_review_api_roundtrip(tmp_path, monkeypatch):
    import pipeline  # noqa: F401
    pytest.importorskip("fastapi")
    main = pytest.importorskip("api.main", reason="the review API (api/) is not in this checkout")
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "REVIEWS", tmp_path / "reviews.jsonl")
    if not (config.CURATED / "months.parquet").exists():
        pytest.skip("pipeline outputs not built")
    m = main._df("months.parquet").dropna(subset=["passed"]).iloc[0]
    c = TestClient(main.app)
    r = c.post("/reviews", json={"cik": m.cik, "seq": int(m.seq), "decision": "needs_info", "reviewer": "test", "comment": "x"})
    assert r.status_code == 201 and r.json()["rules_version"]
    assert c.post("/reviews", json={"cik": m.cik, "seq": int(m.seq), "decision": "maybe", "reviewer": "t"}).status_code == 422
    assert len(c.get("/reviews", params={"cik": m.cik}).json()) == 1


def test_labeled_rules_read_fixture():
    from pipeline import labels
    text = certs.to_text((Path(__file__).parent / "fixtures" / "sdart2019-1_m06_ex991.htm").read_text(encoding="utf-8", errors="ignore"))
    trust = "Santander Drive Auto Receivables Trust 2019-1"
    for item in ("end_balance", "begin_balance", "dq31_60", "dq61_90", "charged_off"):
        v, lab = labels.read(trust, item, text)
        assert v is not None and v >= 0, item
    assert labels.read("Unknown Trust", "end_balance", text) == (None, None)


def test_months_numbered_by_calendar_not_filing_order():
    import pandas as pd
    from pipeline import discover
    f = pd.DataFrame({
        "form": ["10-D", "10-D", "10-D", "10-D", "10-D/A"],
        "accessionNumber": ["a1", "a2", "a4", "a4b", "a2x"],
        "filingDate": ["2019-03-15", "2019-04-15", "2019-06-15", "2019-06-20", "2019-05-01"],
        "reportDate": ["2019-02-28", "2019-03-31", "2019-05-31", "2019-05-31", "2019-03-31"],
        "primaryDocument": [""] * 5})
    t = discover.monthly_reports(f)
    assert t.seq.tolist() == [1, 2, 4]                 # April missing: May stays month 4, not month 3
    assert t[t.seq == 4].accessionNumber.item() == "a4b" and t[t.seq == 4].duplicates.item() == 1
    assert t[t.seq == 4].gap_before.item() == 1
    assert bool(t[t.seq == 2].amended.item())


# ---------------------------------------------------------------- finding the trusts (discover.find_trusts)

OUR_12 = ["1765910", "1807634", "1830976",    # Santander Drive 2019-1, 2020-1, 2020-4
          "1765880", "1784564", "1829012",    # AmeriCredit 2019-1, 2019-3, 2020-3
          "1763799", "1785489", "1793667",    # Ally 2019-1, 2019-3, 2019-4
          "1762278", "1796587", "1825300"]    # CarMax 2019-1, 2020-1, 2020-4


@pytest.mark.parametrize("name,keep", [
    ("CarMax Auto Owner Trust 2019-1  (CIK 0001762278)", True),
    ("AmeriCredit Automobile Receivables Trust 2020-3", True),
    ("BMW Vehicle Owner Trust 2019-A", True),                    # no 'auto' in the name
    ("CarMax Select Receivables Trust 2024-A", True),            # the lender's name is the vehicle word
    ("Harley-Davidson Motorcycle Trust 2020-A", True),
    ("Nissan Auto Lease Trust 2020-A", False),                   # lease trust
    ("GM Financial Automobile Leasing Trust 2021-1", False),     # lease trust
    ("CarMax Auto Funding LLC", False),                          # the lender's company files with the trust
    ("Wells Fargo Commercial Mortgage Trust 2019-C50", False),   # not a car loan
    ("Automotive Trustee Services Inc", False),                  # words that only contain 'auto' and 'trust'
])
def test_car_loan_trust_names(name, keep):
    from pipeline import discover
    assert discover.is_auto_loan_trust(name) is keep


def test_reference_trust_list_picks_our_12_trusts():
    """The committed list (searched 2 Dec 2026) reproduces the 12 trusts we processed, with no download."""
    from pipeline import discover
    t = discover.load_trusts()
    assert len(t) == 501 and list(t.columns) == discover.TRUST_COLUMNS
    assert t.trust.map(discover.is_auto_loan_trust).all()
    assert (t.status == ["finished" if d < config.FINISHED_BEFORE else "active" for d in t.last_abs_ee]).all()
    assert list(discover.select_cohort().cik) == OUR_12


def _search_answer(total, filings, relation="eq"):
    """A fake SEC full-text search answer: filings are (ciks, display names, filing date)."""
    return {"hits": {"total": {"value": total, "relation": relation},
                     "hits": [{"_source": {"ciks": c, "display_names": n, "file_date": d}} for c, n, d in filings]}}


def _fake_search(monkeypatch, answer):
    """Route edgar.get_json to answer(start date, offset); return the list of (start, end, offset) asked for."""
    asked = []

    def get_json(url):
        q = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
        asked.append((q["startdt"], q["enddt"], int(q["from"])))
        return answer(q["startdt"], int(q["from"]))
    monkeypatch.setattr(edgar, "get_json", get_json)
    return asked


def test_find_trusts_pages_through_every_month(monkeypatch):
    import datetime as dt
    from pipeline import discover
    carmax = (["0000000001"], ["CarMax Auto Owner Trust 2019-1  (CIK 0000000001)"])
    pages = {
        ("2019-01-01", 0): _search_answer(3, [
            (["0000000001", "0000000009"], [carmax[1][0], "CarMax Auto Funding LLC  (CIK 0000000009)"], "2019-01-10"),
            (["0000000002"], ["Nissan Auto Lease Trust 2019-A  (CIK 0000000002)"], "2019-01-15")]),
        ("2019-01-01", 2): _search_answer(3, [(*carmax, "2019-01-25")]),
        ("2019-02-01", 0): _search_answer(1, [(["0000000003"], ["Ally Auto Receivables Trust 2019-1  (CIK 0000000003)"],
                                               "2019-02-07")]),
    }
    asked = _fake_search(monkeypatch, lambda start, offset: pages[(start, offset)])
    t = discover.find_trusts(dt.date(2019, 1, 1), dt.date(2019, 3, 1))
    assert asked == [("2019-01-01", "2019-01-31", 0), ("2019-01-01", "2019-01-31", 2), ("2019-02-01", "2019-02-28", 0)]
    assert t.to_dict("records") == [
        {"cik": "0000000001", "trust": carmax[1][0], "first_abs_ee": "2019-01-10", "last_abs_ee": "2019-01-25",
         "abs_ee_filings": 2, "status": "finished"},
        {"cik": "0000000003", "trust": "Ally Auto Receivables Trust 2019-1  (CIK 0000000003)",
         "first_abs_ee": "2019-02-07", "last_abs_ee": "2019-02-07", "abs_ee_filings": 1, "status": "finished"}]


@pytest.mark.parametrize("answer,message", [
    (RuntimeError("failed after 6 tries"), "failed after 6 tries"),    # SEC did not answer
    (_search_answer(10000, [], relation="gte"), "more ABS-EE results"),  # more results than one search can page
    (_search_answer(5, []), "stopped after 0 of 5"),                    # SEC returned fewer results than it counted
])
def test_find_trusts_stops_instead_of_skipping_a_month(monkeypatch, answer, message):
    import datetime as dt
    from pipeline import discover

    def reply(start, offset):
        if isinstance(answer, Exception):
            raise answer
        return answer
    _fake_search(monkeypatch, reply)
    with pytest.raises(RuntimeError, match=message):
        discover.find_trusts(dt.date(2019, 1, 1), dt.date(2019, 2, 1))


def test_a_new_search_never_overwrites_the_reference_list(tmp_path, monkeypatch):
    import hashlib
    import pandas as pd
    from pipeline import discover, run
    before = hashlib.sha256(config.TRUSTS_CSV.read_bytes()).hexdigest()
    found = pd.DataFrame([["0000000001", "CarMax Auto Owner Trust 2030-1", "2030-01-10", "2030-01-10", 1, "active"]],
                         columns=discover.TRUST_COLUMNS)
    monkeypatch.setattr(discover, "find_trusts", lambda: found)
    monkeypatch.setattr(config, "STATE", tmp_path)
    run.step_trusts()
    assert hashlib.sha256(config.TRUSTS_CSV.read_bytes()).hexdigest() == before
    assert pd.read_csv(tmp_path / "trusts_found.csv", dtype={"cik": str}).cik.tolist() == ["0000000001"]


# ---------------------------------------------------------------- PR #30 review (Lokesh, Dec 11)

SDART = "Santander Drive Auto Receivables Trust 2019-1"


def _sdart_totals(text):
    from pipeline import labels
    totals = {k: 0.0 for k in reconcile.CORE}
    for k in labels.RULES[labels._lender(SDART)]:
        totals[k] = labels.read(SDART, k, text)[0]
    return totals


def test_zero_against_a_nonzero_report_line_is_a_mismatch():
    """Review example: every labeled total from the Santander report, except charged_off set to 0."""
    text = certs.to_text((FIX / "sdart2019-1_m06_ex991.htm").read_text(encoding="utf-8", errors="ignore"))
    totals = _sdart_totals(text)
    totals["charged_off"] = 0.0
    passed, _, items, zero_items = reconcile.reconcile(totals, certs.number_spans(text), text, trust=SDART)
    co = next(i for i in items if i["item"] == "charged_off")
    assert co["status"] == "NOT_FOUND" and co["certificate_nearest"] == pytest.approx(5940159.20)
    assert "charged_off" not in zero_items
    assert passed      # the month rule (both balances + 2 of 4 dollar totals) still holds; the item itself does not


def test_zero_against_a_zero_report_line_stays_a_verified_zero():
    text = certs.to_text((FIX / "sdart2019-1_m06_ex991.htm").read_text(encoding="utf-8", errors="ignore"))
    text = text.replace("5,940,159.20", "0.00")
    totals = _sdart_totals(text)
    assert totals["charged_off"] == 0.0
    _, _, items, zero_items = reconcile.reconcile(totals, certs.number_spans(text), text, trust=SDART)
    co = next(i for i in items if i["item"] == "charged_off")
    assert co["status"] == "ZERO" and co["method"] == "label" and "charged_off" in zero_items


def test_only_verified_matches_feed_downstream_metrics():
    import duckdb
    from pipeline import metrics
    rows = [("EXACT", "label"), ("ROUNDED", "label"), ("ZERO", "label"), ("ZERO", "search"), ("NOT_FOUND", "label"),
            ("CLOSE", "label"), ("LABEL_MISSING", "label")]
    got = duckdb.sql(f"select {metrics.MATCHED} from (values {', '.join(map(str, rows))}) t(status, method)").fetchall()
    assert [g[0] for g in got] == [True, True, True, False, False, False, False]


def test_report_reads_what_the_gold_check_writes(tmp_path, monkeypatch):
    """Producer -> consumer: gold.check_month() output (real strict check on the sample XML) renders in report.py."""
    import hashlib
    import shutil
    from pipeline import gold, report
    cik, seq = "1", 1
    url = "https://www.sec.gov/Archives/edgar/data/1/000000000122000001/sample.xml"
    monkeypatch.setattr(gold, "GOLD", tmp_path / "gold")
    monkeypatch.setattr(config, "LOAN_MONTH", tmp_path / "loan_month")
    (tmp_path / "gold").mkdir()
    xml = tmp_path / "gold" / f"{cik}_{seq:03d}_ex102.xml"
    shutil.copy(FIX / "sec_sample_autoloan.xml", xml)
    sha = hashlib.sha256(xml.read_bytes()).hexdigest()
    monkeypatch.setattr(gold, "_manifest_hash", lambda c, s: (sha, url))
    out = tmp_path / "loan_month" / f"cik={cik}" / f"seq={seq:03d}.parquet"
    out.parent.mkdir(parents=True)
    parse.parse_ex102(xml, out, {"cik": cik, "seq": str(seq), "loan_accession": "0000000001-22-000001"})
    month = gold.check_month(cik, seq)
    table = report.gold_table({"months": [month]})
    assert list(table.columns) == [*report.GOLD_COLUMNS, "repeated_loan_ids"]
    row = table.iloc[0]
    assert row["status"] == "PASS" and bool(row["hash_matches"]) and row["mismatches"] == 0
    assert row["xml_loans"] == row["parquet_loans"] > 0 and row["repeated_loan_ids"] == 0
    assert "| PASS |" in report._md(table) and "| PASS |" in report.gold_section({"months": [month]})
    # a file written by the old check (Dec 2) is not shown as a result and does not crash the report
    old = {"rules_version": "2026-12-02.r5-labels", "months": [{"cik": cik, "seq": seq, "fields_in_xml": 60,
                                                                 "empty_values": 3, "mismatches": 0}]}
    assert "old gold check" in report.gold_section(old)


def test_a_saved_result_from_older_rules_is_recomputed(tmp_path, monkeypatch):
    """Follow-up review: a month saved before the zero fix (old rules version, charged_off 0 marked ZERO)
    must be checked again on the next run, not reused."""
    import json
    from pipeline import ingest, metrics
    old_version = "2026-12-02.r6-labels-ex103"
    assert config.RULES_VERSION != old_version            # the zero fix changed the rules, so the version moved
    monkeypatch.setattr(config, "RAW", tmp_path / "raw")
    monkeypatch.setattr(config, "LOAN_MONTH", tmp_path / "loan_month")
    monkeypatch.setattr(ingest, "RECON_DIR", tmp_path / "recon")
    (tmp_path / "recon").mkdir()
    m = {"cik": "1765910", "seq": 6, "trust": SDART, "tend_accession": "0001765910-19-000001",
         "cert_url": "https://www.sec.gov/x/ex991.htm", "loan_url": "https://www.sec.gov/x/ex102.xml",
         "n_reports": 1, "filed": "2019-07-15", "report_date": "2019-06-30"}
    cert, pq_path = ingest.paths(m)
    cert.parent.mkdir(parents=True)
    cert.write_bytes((FIX / "sdart2019-1_m06_ex991.htm").read_bytes())
    pq_path.parent.mkdir(parents=True)
    pq_path.write_bytes(b"")                               # loan file already converted (totals come from below)
    text = certs.to_text(cert.read_text(encoding="utf-8", errors="ignore"))
    totals = _sdart_totals(text)
    totals.update(charged_off=0.0, rows=1, period_end=None)
    monkeypatch.setattr(reconcile, "loan_totals", lambda p: dict(totals))
    stale = {**{k: m[k] for k in ("cik", "seq", "trust", "tend_accession", "n_reports", "filed", "report_date")},
             "rules_version": old_version, "passed": True,
             "items": [{"item": "charged_off", "value": 0.0, "status": "ZERO", "method": "label"}]}
    done = tmp_path / "recon" / "1765910_006.json"
    done.write_text(json.dumps(stale))

    rec = ingest.ingest_month(m)

    co = next(i for i in rec["items"] if i["item"] == "charged_off")
    assert co["status"] == "NOT_FOUND" and co["certificate_nearest"] == pytest.approx(5940159.20)
    assert rec["rules_version"] == config.RULES_VERSION
    assert json.loads(done.read_text()) == rec             # the corrected result replaced the saved one
    import duckdb
    ok = duckdb.sql(f"select {metrics.MATCHED} from (values ('{co['status']}', '{co['method']}')) t(status, method)")
    assert ok.fetchall() == [(False,)]                     # so it no longer feeds the downstream metrics
