"""Daily metrics, stored in daily_stats and used for the Excel tracker + dashboard trends."""
from __future__ import annotations

import json
import sqlite3
import statistics
from collections import Counter
from datetime import date, timedelta

from .normalize import LAKH, experience_band


def compute(conn: sqlite3.Connection, run_date: date, run_id: int) -> dict:
    d = run_date.isoformat()
    jobs = conn.execute("SELECT * FROM jobs").fetchall()
    active = [j for j in jobs if j["status"] == "active"]
    prev = conn.execute("SELECT stats FROM daily_stats WHERE run_date < ? ORDER BY run_date DESC LIMIT 1",
                        (d,)).fetchone()
    prev_active = json.loads(prev["stats"])["active_jobs"] if prev else None

    def count(key_fn, rows=active, multi=False) -> dict:
        c: Counter = Counter()
        for j in rows:
            k = key_fn(j)
            if multi:
                for v in (k or ["Not stated"]):
                    c[v] += 1
            else:
                c[k or "Not stated"] += 1
        return dict(c.most_common())

    salaried = [j for j in active if j["salary_min_inr"]]
    mids = [((j["salary_min_inr"] + (j["salary_max_inr"] or j["salary_min_inr"])) / 2) / LAKH
            for j in salaried]
    week_ago = (run_date - timedelta(days=7)).isoformat()

    sources = [dict(r) for r in conn.execute(
        "SELECT source, status, fetched, matched, error FROM source_runs WHERE run_id=? ORDER BY source",
        (run_id,))]
    active_by_source = Counter(r[0] for r in conn.execute(
        "SELECT source FROM postings WHERE status='active'"))

    return {
        "run_date": d,
        "is_baseline": prev is None,
        "sources_ok": sum(1 for s in sources if s["status"] == "ok"),
        "sources_failed": sum(1 for s in sources if s["status"] != "ok"),
        "active_jobs": len(active),
        "new_jobs": sum(1 for j in active if j["first_seen"] == d),
        "gone_jobs": sum(1 for j in jobs if j["status"] == "gone" and j["gone_date"] == d),
        "net_change": None if prev_active is None else len(active) - prev_active,
        "posted_last_7_days": sum(1 for j in active if (j["posted_date"] or "") >= week_ago),
        "salesforce_inc_jobs": sum(1 for j in active if j["is_salesforce_inc"]),
        "mulesoft_tagged_jobs": sum(1 for j in active if j["is_mulesoft"]),
        "remote_jobs": sum(1 for j in active if j["is_remote"]),
        "jobs_with_posted_salary": len(salaried),
        "median_salary_lpa": round(statistics.median(mids), 1) if mids else None,
        "jobs_with_experience": sum(1 for j in active if j["exp_min"] is not None),
        "multi_source_jobs": sum(1 for j in active if j["n_sources"] > 1),
        # Jooble is a sample source with a 7-day expiry; tracked separately so its
        # ranking churn is visible and can be subtracted from the main trend.
        "jooble_only_jobs": sum(1 for j in active if set((j["sources"] or "").split(",")) == {"jooble"}),
        "by_role": count(lambda j: j["role"]),
        "by_seniority": count(lambda j: j["seniority"]),
        "by_city": count(lambda j: json.loads(j["cities"] or "[]")
                         + (["Remote"] if j["is_remote"] else []), multi=True),
        "by_experience": count(lambda j: experience_band(j["exp_min"])),
        "by_product": count(lambda j: json.loads(j["products"] or "[]"), multi=True),
        "by_company": count(lambda j: j["company"]),
        "by_source_active_postings": dict(active_by_source.most_common()),
        "source_health": sources,
    }


def save(conn: sqlite3.Connection, run_date: date, run_id: int, stats: dict) -> None:
    # Re-running on the same day replaces that day's row (user decision).
    conn.execute("INSERT OR REPLACE INTO daily_stats(run_date, run_id, stats) VALUES (?,?,?)",
                 (run_date.isoformat(), run_id, json.dumps(stats)))
