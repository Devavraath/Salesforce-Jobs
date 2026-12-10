"""SQLite storage, posting lifecycle (active/gone) and cross-source de-duplication."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date      TEXT NOT NULL,          -- IST calendar date
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running'   -- running | ok | partial | failed
);

CREATE TABLE IF NOT EXISTS source_runs (
    run_id         INTEGER NOT NULL REFERENCES runs(id),
    run_date       TEXT NOT NULL,
    source         TEXT NOT NULL,
    status         TEXT NOT NULL,          -- ok | failed
    fetched        INTEGER NOT NULL DEFAULT 0,
    matched        INTEGER NOT NULL DEFAULT 0, -- Salesforce + India
    rejected       TEXT,                   -- JSON {reason: count}
    error          TEXT,
    duration_s     REAL,
    PRIMARY KEY (run_id, source)
);

CREATE TABLE IF NOT EXISTS postings (
    id                     TEXT PRIMARY KEY,    -- "{source}:{source_job_id}"
    source                 TEXT NOT NULL,
    source_kind            TEXT NOT NULL,       -- company | aggregator
    source_job_id          TEXT NOT NULL,
    job_id                 TEXT,                -- de-dup cluster id
    company                TEXT NOT NULL,
    company_key            TEXT NOT NULL,
    title                  TEXT NOT NULL,
    title_key              TEXT NOT NULL,
    url                    TEXT,
    locations_raw          TEXT,                -- JSON list
    cities                 TEXT,                -- JSON list (canonical)
    region                 TEXT,
    is_remote              INTEGER NOT NULL DEFAULT 0,
    is_hybrid              INTEGER NOT NULL DEFAULT 0,
    description            TEXT,
    description_is_snippet INTEGER NOT NULL DEFAULT 0,
    posted_date            TEXT,
    posted_date_exact      INTEGER NOT NULL DEFAULT 1,
    exp_min                REAL,
    exp_max                REAL,
    exp_method             TEXT,                -- structured | parsed | NULL
    salary_min_inr         REAL,
    salary_max_inr         REAL,
    salary_method          TEXT,                -- structured | parsed | NULL
    employment_type        TEXT,
    role                   TEXT,
    seniority              TEXT,
    products               TEXT,                -- JSON list
    is_mulesoft            INTEGER NOT NULL DEFAULT 0,
    is_salesforce_inc      INTEGER NOT NULL DEFAULT 0,
    match_reason           TEXT,
    first_seen             TEXT NOT NULL,
    last_seen              TEXT NOT NULL,
    status                 TEXT NOT NULL DEFAULT 'active',  -- active | gone
    gone_date              TEXT,
    updated_at             TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_postings_source_status ON postings(source, status);
CREATE INDEX IF NOT EXISTS ix_postings_job ON postings(job_id);
CREATE INDEX IF NOT EXISTS ix_postings_dedupe ON postings(company_key, title_key);

-- Postings a source returned that were NOT counted, with the reason (audit trail).
CREATE TABLE IF NOT EXISTS rejected_postings (
    run_date   TEXT NOT NULL,
    source     TEXT NOT NULL,
    source_job_id TEXT NOT NULL,
    company    TEXT,
    title      TEXT,
    locations  TEXT,
    url        TEXT,
    reason     TEXT NOT NULL,
    PRIMARY KEY (run_date, source, source_job_id)
);

-- Paragraphs learned as boilerplate per source (stripped before classification).
CREATE TABLE IF NOT EXISTS source_boilerplate (
    source    TEXT NOT NULL,
    paragraph TEXT NOT NULL,
    PRIMARY KEY (source, paragraph)
);

-- One row per run date with every tracker metric; the Excel tracker is built from this.
CREATE TABLE IF NOT EXISTS daily_stats (
    run_date   TEXT PRIMARY KEY,
    run_id     INTEGER NOT NULL,
    stats      TEXT NOT NULL      -- JSON
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def now_iso() -> str:
    return datetime.now(config.IST).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------
def start_run(conn: sqlite3.Connection, run_date: date) -> int:
    cur = conn.execute("INSERT INTO runs(run_date, started_at) VALUES (?, ?)",
                       (run_date.isoformat(), now_iso()))
    conn.commit()
    return int(cur.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int, status: str) -> None:
    conn.execute("UPDATE runs SET finished_at=?, status=? WHERE id=?", (now_iso(), status, run_id))
    conn.commit()


def record_source_run(conn, run_id: int, run_date: date, source: str, status: str,
                      fetched: int, matched: int, rejected: dict, error: str | None,
                      duration_s: float) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO source_runs
           (run_id, run_date, source, status, fetched, matched, rejected, error, duration_s)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (run_id, run_date.isoformat(), source, status, fetched, matched,
         json.dumps(rejected), error, round(duration_s, 2)))


# ---------------------------------------------------------------------------
# Postings
# ---------------------------------------------------------------------------
UPSERT_COLUMNS = [
    "id", "source", "source_kind", "source_job_id", "company", "company_key", "title",
    "title_key", "url", "locations_raw", "cities", "region", "is_remote", "is_hybrid",
    "description", "description_is_snippet", "posted_date", "posted_date_exact", "exp_min",
    "exp_max", "exp_method", "salary_min_inr", "salary_max_inr", "salary_method",
    "employment_type", "role", "seniority", "products", "is_mulesoft", "is_salesforce_inc",
    "match_reason",
]


def upsert_posting(conn: sqlite3.Connection, row: dict, run_date: date) -> bool:
    """Insert or refresh a posting seen in today's run. Returns True if it is new."""
    d = run_date.isoformat()
    existing = conn.execute("SELECT first_seen, posted_date FROM postings WHERE id=?",
                            (row["id"],)).fetchone()
    if existing:
        # Keep the earliest known posted date; relative dates ("3 days ago") drift.
        if existing["posted_date"] and row.get("posted_date"):
            row["posted_date"] = min(existing["posted_date"], row["posted_date"])
        elif existing["posted_date"]:
            row["posted_date"] = existing["posted_date"]
        sets = ", ".join(f"{c}=?" for c in UPSERT_COLUMNS[1:])
        conn.execute(
            f"UPDATE postings SET {sets}, last_seen=?, status='active', gone_date=NULL, updated_at=? "
            f"WHERE id=?",
            [row[c] for c in UPSERT_COLUMNS[1:]] + [d, now_iso(), row["id"]])
        return False
    cols = UPSERT_COLUMNS + ["first_seen", "last_seen", "status", "updated_at"]
    conn.execute(
        f"INSERT INTO postings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        [row[c] for c in UPSERT_COLUMNS] + [d, d, "active", now_iso()])
    return True


def record_rejections(conn, run_date: date, rows: list[dict]) -> None:
    conn.executemany(
        """INSERT OR REPLACE INTO rejected_postings
           (run_date, source, source_job_id, company, title, locations, url, reason)
           VALUES (:run_date, :source, :source_job_id, :company, :title, :locations, :url, :reason)""",
        [{**r, "run_date": run_date.isoformat()} for r in rows])


def prune_rejections(conn, keep_days: int = 14) -> None:
    cutoff = (datetime.now(config.IST).date() - timedelta(days=keep_days)).isoformat()
    conn.execute("DELETE FROM rejected_postings WHERE run_date < ?", (cutoff,))


def apply_gone_rule(conn: sqlite3.Connection, source: str, run_date: date) -> int:
    """Mark a source's postings gone once missing from GONE_AFTER_MISSED_RUNS
    consecutive *successful* runs of that source. Call only after the source
    succeeded today. Returns how many postings were marked gone."""
    n = config.GONE_AFTER_MISSED_RUNS
    ok_dates = [r[0] for r in conn.execute(
        """SELECT DISTINCT run_date FROM source_runs
           WHERE source=? AND status='ok' AND run_date<=?
           ORDER BY run_date DESC LIMIT ?""", (source, run_date.isoformat(), n))]
    if len(ok_dates) < n:
        return 0
    oldest_of_window = ok_dates[-1]   # posting must not have been seen in any of the last n ok runs
    cur = conn.execute(
        """UPDATE postings SET status='gone', gone_date=?, updated_at=?
           WHERE source=? AND status='active' AND last_seen < ?""",
        (run_date.isoformat(), now_iso(), source, oldest_of_window))
    return cur.rowcount


def apply_expiry(conn: sqlite3.Connection, source: str, run_date: date, days: int) -> int:
    """For sample-only sources: gone once not seen for more than `days` days."""
    cutoff = (run_date - timedelta(days=days)).isoformat()
    cur = conn.execute(
        """UPDATE postings SET status='gone', gone_date=?, updated_at=?
           WHERE source=? AND status='active' AND last_seen < ?""",
        (run_date.isoformat(), now_iso(), source, cutoff))
    return cur.rowcount


# ---------------------------------------------------------------------------
# De-duplication
# ---------------------------------------------------------------------------
def _ref_date(row) -> date:
    return date.fromisoformat(row["posted_date"] or row["first_seen"])


def assign_job_ids(conn: sqlite3.Connection) -> None:
    """Cluster postings from different sources that describe the same job.

    Same company_key + title_key, overlapping city (or one side has no city),
    reference dates within DEDUPE_WINDOW_DAYS, and from different sources.
    Postings from the same source are never merged (separate requisitions).
    Re-run from scratch each time so the result never depends on run order.
    """
    rows = conn.execute(
        """SELECT id, source, source_kind, company_key, title_key, cities, posted_date, first_seen
           FROM postings ORDER BY (source_kind='company') DESC, first_seen, id""").fetchall()
    groups: dict[tuple[str, str], list] = {}
    for r in rows:
        groups.setdefault((r["company_key"], r["title_key"]), []).append(r)

    window = timedelta(days=config.DEDUPE_WINDOW_DAYS)
    assignments: list[tuple[str, str]] = []
    for members in groups.values():
        clusters: list[dict] = []   # {"id", "sources", "cities", "dates"}
        for r in members:
            cities = set(json.loads(r["cities"] or "[]"))
            ref = _ref_date(r)
            target = None
            for c in clusters:
                if r["source"] in c["sources"]:
                    continue
                if cities and c["cities"] and not (cities & c["cities"]):
                    continue
                if not any(abs(ref - d) <= window for d in c["dates"]):
                    continue
                target = c
                break
            if target is None:
                target = {"id": r["id"], "sources": set(), "cities": set(), "dates": []}
                clusters.append(target)
            target["sources"].add(r["source"])
            target["cities"] |= cities
            target["dates"].append(ref)
            assignments.append((target["id"], r["id"]))
    conn.executemany("UPDATE postings SET job_id=? WHERE id=?", assignments)


JOBS_VIEW = """
DROP VIEW IF EXISTS jobs;
CREATE VIEW jobs AS
WITH ranked AS (
    SELECT p.*,
           ROW_NUMBER() OVER (
               PARTITION BY job_id
               ORDER BY (source_kind='company') DESC, (status='active') DESC, first_seen, id
           ) AS rn,
           -- A job's status follows its company career-site posting when one exists
           -- (the employer is authoritative); otherwise it is active if any aggregator
           -- posting is still active.
           MAX(CASE WHEN source_kind='company' THEN 1 ELSE 0 END) OVER (PARTITION BY job_id) AS has_company,
           MAX(CASE WHEN source_kind='company' AND status='active' THEN 1 ELSE 0 END) OVER (PARTITION BY job_id) AS company_active,
           MAX(CASE WHEN status='active' THEN 1 ELSE 0 END) OVER (PARTITION BY job_id) AS any_active,
           MIN(first_seen) OVER (PARTITION BY job_id) AS job_first_seen,
           MAX(last_seen) OVER (PARTITION BY job_id) AS job_last_seen,
           MAX(gone_date) OVER (PARTITION BY job_id) AS job_gone_date,
           MIN(posted_date) OVER (PARTITION BY job_id) AS job_posted_date,
           COUNT(*) OVER (PARTITION BY job_id) AS n_sources,
           GROUP_CONCAT(source, ',') OVER (PARTITION BY job_id) AS sources_concat,
           -- Fill gaps from another posting of the same job when the canonical one lacks
           -- them; each pair (min/max/method) is taken from ONE posting, company first.
           FIRST_VALUE(exp_min) OVER w_exp AS f_exp_min,
           FIRST_VALUE(exp_max) OVER w_exp AS f_exp_max,
           FIRST_VALUE(exp_method) OVER w_exp AS f_exp_method,
           FIRST_VALUE(salary_min_inr) OVER w_sal AS f_salary_min,
           FIRST_VALUE(salary_max_inr) OVER w_sal AS f_salary_max,
           FIRST_VALUE(salary_method) OVER w_sal AS f_salary_method
    FROM postings p
    WINDOW w_exp AS (PARTITION BY job_id ORDER BY exp_min IS NULL, (source_kind='company') DESC, id
                     ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING),
           w_sal AS (PARTITION BY job_id ORDER BY salary_min_inr IS NULL, (source_kind='company') DESC, id
                     ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
SELECT job_id,
       id AS canonical_posting_id,
       source AS canonical_source,
       sources_concat AS sources,
       n_sources,
       company, title, url, cities, region, is_remote, is_hybrid,
       job_posted_date AS posted_date,
       posted_date_exact,
       f_exp_min AS exp_min, f_exp_max AS exp_max, f_exp_method AS exp_method,
       f_salary_min AS salary_min_inr, f_salary_max AS salary_max_inr, f_salary_method AS salary_method,
       employment_type, role, seniority, products, is_mulesoft, is_salesforce_inc,
       match_reason, description_is_snippet,
       job_first_seen AS first_seen,
       job_last_seen AS last_seen,
       CASE WHEN has_company=1 THEN (CASE WHEN company_active=1 THEN 'active' ELSE 'gone' END)
            ELSE (CASE WHEN any_active=1 THEN 'active' ELSE 'gone' END) END AS status,
       CASE WHEN (has_company=1 AND company_active=0) OR (has_company=0 AND any_active=0)
            THEN job_gone_date END AS gone_date
FROM ranked WHERE rn=1;
"""


def ensure_views(conn: sqlite3.Connection) -> None:
    conn.executescript(JOBS_VIEW)


def load_boilerplate(conn, source: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT paragraph FROM source_boilerplate WHERE source=?", (source,))}


def save_boilerplate(conn, source: str, paragraphs: set[str]) -> None:
    conn.executemany("INSERT OR IGNORE INTO source_boilerplate(source, paragraph) VALUES (?, ?)",
                     [(source, p) for p in paragraphs])
