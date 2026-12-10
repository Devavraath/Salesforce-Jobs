import json
from datetime import date, timedelta
from sfjobs import db

def row(source, sid, title="Salesforce Developer", company="Infosys", city="Bengaluru",
        kind="company", posted="2026-12-01"):
    return {"id": f"{source}:{sid}", "source": source, "source_kind": kind, "source_job_id": sid,
            "company": company, "company_key": company.lower(), "title": title,
            "title_key": " ".join(sorted(title.lower().split())), "url": "u",
            "locations_raw": "[]", "cities": json.dumps([city] if city else []), "region": None,
            "is_remote": 0, "is_hybrid": 0, "description": "", "description_is_snippet": 0,
            "posted_date": posted, "posted_date_exact": 1, "exp_min": None, "exp_max": None,
            "exp_method": None, "salary_min_inr": None, "salary_max_inr": None, "salary_method": None,
            "employment_type": None, "role": "Developer / Engineer", "seniority": "Mid",
            "products": "[]", "is_mulesoft": 0, "is_salesforce_inc": 0, "match_reason": "title"}

def day(conn, d, source, rows, ok=True):
    rid = db.start_run(conn, d)
    if ok:
        for r in rows:
            db.upsert_posting(conn, r, d)
    db.record_source_run(conn, rid, d, source, "ok" if ok else "failed", len(rows), len(rows), {}, None, 0)
    if ok:
        db.apply_gone_rule(conn, source, d)
    conn.commit()

def status(conn, pid):
    return conn.execute("SELECT status, gone_date FROM postings WHERE id=?", (pid,)).fetchone()

def test_gone_after_two_missed_successful_runs(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    d0 = date(2026, 12, 1)
    a, b = row("s", "1"), row("s", "2", title="Salesforce Admin")
    day(conn, d0, "s", [a, b])
    day(conn, d0 + timedelta(1), "s", [a])          # b missed once -> still active
    assert status(conn, "s:2")["status"] == "active"
    day(conn, d0 + timedelta(2), "s", [], ok=False)  # failed run doesn't count
    assert status(conn, "s:2")["status"] == "active"
    day(conn, d0 + timedelta(3), "s", [a])          # b missed twice (successful runs) -> gone
    s = status(conn, "s:2")
    assert s["status"] == "gone" and s["gone_date"] == "2026-12-04"
    assert status(conn, "s:1")["status"] == "active"
    day(conn, d0 + timedelta(4), "s", [a, b])       # reappears -> active again
    assert status(conn, "s:2")["status"] == "active"

def test_same_day_rerun_does_not_double_count(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    d0 = date(2026, 12, 1)
    a, b = row("s", "1"), row("s", "2", title="Salesforce Admin")
    day(conn, d0, "s", [a, b])
    day(conn, d0 + timedelta(1), "s", [a])
    day(conn, d0 + timedelta(1), "s", [a])           # rerun same day
    assert status(conn, "s:2")["status"] == "active"

def test_dedupe_prefers_company_and_respects_rules(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    d = date(2026, 12, 5)
    company = row("workday:infosys", "R1")
    agg = row("adzuna", "A1", kind="aggregator", posted="2026-12-03")
    agg_other_city = row("adzuna", "A2", kind="aggregator", city="Pune")
    agg_old = row("jooble", "J1", kind="aggregator", posted="2026-09-01")
    same_source_twin = row("workday:infosys", "R2")      # separate requisition, never merged
    for r in (company, agg, agg_other_city, agg_old, same_source_twin):
        db.upsert_posting(conn, r, d)
    db.assign_job_ids(conn); db.ensure_views(conn)
    jid = dict(conn.execute("SELECT id, job_id FROM postings").fetchall())
    assert jid["adzuna:A1"] == jid["workday:infosys:R1"]
    assert jid["adzuna:A2"] != jid["workday:infosys:R1"]
    assert jid["jooble:J1"] != jid["workday:infosys:R1"]
    assert jid["workday:infosys:R2"] != jid["workday:infosys:R1"]
    job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (jid["adzuna:A1"],)).fetchone()
    assert job["canonical_source"] == "workday:infosys" and job["n_sources"] == 2

def test_company_site_status_wins(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    d = date(2026, 12, 5)
    db.upsert_posting(conn, row("workday:infosys", "R1"), d)
    db.upsert_posting(conn, row("adzuna", "A1", kind="aggregator"), d)
    conn.execute("UPDATE postings SET status='gone', gone_date='2026-12-07' WHERE id='workday:infosys:R1'")
    db.assign_job_ids(conn); db.ensure_views(conn)
    jobs = conn.execute("SELECT status, gone_date FROM jobs").fetchall()
    assert [tuple(j) for j in jobs] == [("gone", "2026-12-07")]

def test_sample_source_expiry(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    d0 = date(2026, 12, 1)
    db.upsert_posting(conn, row("jooble", "1", kind="aggregator"), d0)
    assert db.apply_expiry(conn, "jooble", d0 + timedelta(7), 7) == 0     # seen exactly 7 days ago: still counts
    assert db.apply_expiry(conn, "jooble", d0 + timedelta(8), 7) == 1     # 8 days unseen: gone
    assert status(conn, "jooble:1")["status"] == "gone"
