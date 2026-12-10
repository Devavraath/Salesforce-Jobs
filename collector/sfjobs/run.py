"""Daily run: fetch every source, store, apply the gone rule, de-dupe, stats, tracker.

Usage:
    python -m sfjobs.run                 # full daily run (what launchd calls)
    python -m sfjobs.run --only adzuna   # one source (testing; still writes DB + tracker)
    python -m sfjobs.run --db /tmp/x.db --tracker /tmp/x.xlsx   # throwaway test run
"""
from __future__ import annotations

import argparse
import fcntl
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from . import config, db, stats, tracker
from .http import Http, redact
from .pipeline import process
from .sources import all_sources

log = logging.getLogger("sfjobs")


def _setup_logging(run_date) -> Path:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    logfile = config.LOG_DIR / f"run-{run_date.isoformat()}.log"
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(logfile), logging.StreamHandler(sys.stdout)])
    return logfile


def _known(conn, source: str) -> dict[str, dict]:
    import json
    return {r["source_job_id"]: {"description": r["description"] or "",
                                 "locations": json.loads(r["locations_raw"] or "[]"),
                                 "posted_date": (datetime.fromisoformat(r["posted_date"]).date()
                                                 if r["posted_date"] else None),
                                 "posted_date_exact": bool(r["posted_date_exact"]),
                                 "url": r["url"], "title": r["title"]}
            for r in conn.execute(
                "SELECT source_job_id, title, description, locations_raw, posted_date, posted_date_exact, url "
                "FROM postings WHERE source=?", (source,))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", help="run only these source names")
    ap.add_argument("--db", type=Path)
    ap.add_argument("--tracker", type=Path)
    args = ap.parse_args(argv)

    config.load_env()
    run_date = datetime.now(config.IST).date()
    logfile = _setup_logging(run_date)

    lock_path = config.DATA_DIR / ".run.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(lock_path, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.error("another run is in progress; exiting")
        return 2

    conn = db.connect(args.db)
    run_id = db.start_run(conn, run_date)
    log.info("run %s started for %s (log: %s)", run_id, run_date, logfile)

    sources = all_sources()
    if args.only:
        sources = [s for s in sources if s.name in args.only]
    ok_sources: list[str] = []
    for src in sources:
        if not src.complete:
            src.allow_incomplete = True   # this orchestrator applies expiry instead of the gone rule
        t0 = time.monotonic()
        http = Http()
        try:
            raws = src.fetch(http, _known(conn, src.name))
            rows, rejected, boilerplate = process(src, raws, db.load_boilerplate(conn, src.name))
            reasons: dict[str, int] = {}
            for r in rejected:
                reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
            with conn:   # one transaction per source: all of it or none of it
                new = sum(db.upsert_posting(conn, row, run_date) for row in rows)
                db.record_rejections(conn, run_date, rejected)
                db.save_boilerplate(conn, src.name, boilerplate)
                db.record_source_run(conn, run_id, run_date, src.name, "ok", len(raws), len(rows),
                                     reasons, None, time.monotonic() - t0)
            ok_sources.append(src.name)
            log.info("%-40s ok: fetched=%d matched=%d new=%d rejected=%s requests=%d",
                     src.name, len(raws), len(rows), new, reasons, http.requests_made)
        except Exception as e:   # a failing source must not stop the others
            with conn:
                db.record_source_run(conn, run_id, run_date, src.name, "failed", 0, 0, {},
                                     redact(f"{type(e).__name__}: {e}")[:500], time.monotonic() - t0)
            log.error("%s FAILED: %s", src.name, redact(f"{type(e).__name__}: {e}"))
            log.debug("traceback", exc_info=True)

    with conn:
        by_name = {s.name: s for s in sources}
        gone = {}
        for name in ok_sources:
            src = by_name[name]
            gone[name] = (db.apply_gone_rule(conn, name, run_date) if src.complete
                          else db.apply_expiry(conn, name, run_date, src.expire_after_days or 7))
        db.assign_job_ids(conn)
        db.prune_rejections(conn)
    db.ensure_views(conn)
    log.info("marked gone: %s", {k: v for k, v in gone.items() if v})

    day = stats.compute(conn, run_date, run_id)
    with conn:
        stats.save(conn, run_date, run_id, day)
    path = tracker.build(conn, args.tracker)
    log.info("active=%s new=%s gone=%s net=%s | tracker: %s", day["active_jobs"], day["new_jobs"],
             day["gone_jobs"], day["net_change"], path)

    status = "ok" if len(ok_sources) == len(sources) else ("failed" if not ok_sources else "partial")
    db.finish_run(conn, run_id, status)
    log.info("run %s finished: %s (%d/%d sources ok)", run_id, status, len(ok_sources), len(sources))
    return 0 if status != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
