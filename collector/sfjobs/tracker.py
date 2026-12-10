"""Excel tracker: rebuilt from daily_stats at the end of every daily run.

The database is the source of truth, so the workbook can always be
regenerated and is never left half-written (written to a temp file, then
moved into place). Only the daily run calls this.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")

SUMMARY_COLUMNS = [
    ("Date", "run_date"),
    ("Active jobs", "active_jobs"),
    ("New today", "new_jobs"),
    ("Gone today", "gone_jobs"),
    ("Net change vs previous run", "net_change"),
    ("Posted in last 7 days", "posted_last_7_days"),
    ("Salesforce Inc. jobs", "salesforce_inc_jobs"),
    ("MuleSoft-tagged jobs", "mulesoft_tagged_jobs"),
    ("Remote jobs", "remote_jobs"),
    ("Jobs with posted salary", "jobs_with_posted_salary"),
    ("Median posted salary (LPA)", "median_salary_lpa"),
    ("Jobs with experience stated", "jobs_with_experience"),
    ("Jobs found on 2+ sources", "multi_source_jobs"),
    ("Jooble-only jobs (sample source)", "jooble_only_jobs"),
    ("Sources OK", "sources_ok"),
    ("Sources failed", "sources_failed"),
    ("Note", "_note"),
]

BREAKDOWNS = [
    ("By Role", "by_role"),
    ("By City", "by_city"),
    ("By Experience", "by_experience"),
    ("By Seniority", "by_seniority"),
    ("By Product", "by_product"),
    ("By Company", "by_company"),
    ("By Source", "by_source_active_postings"),
]

ABOUT = [
    ("What this is", "Daily snapshot of Salesforce-skill job openings in India, one row per daily run."),
    ("Updated by", "The daily collection run only (./scripts/run-daily.sh). Re-running on the same day replaces that day's row."),
    ("Coverage", "Free sources only: Adzuna, Jooble (if enabled), and the career sites of the companies "
                 "listed on the Source Health sheet. Naukri and LinkedIn are NOT covered, so counts are "
                 "a sample of the market, best used for trends."),
    ("Active jobs", "Distinct jobs (duplicates across sources merged) currently open."),
    ("New today", "Jobs first seen in this run. The first run is a baseline, so everything is new."),
    ("Gone today", "Jobs marked closed in this run: missing from 2 consecutive successful runs of their "
                   "source. If a company career site lists the job, its status decides."),
    ("Salary", "Employer-posted salaries only (annual, INR lakhs). Predicted/estimated salaries are excluded."),
    ("By City", "A job listed in several cities counts once in each city, so city totals can exceed Active jobs."),
    ("By Product", "A job can mention several products, so product totals can exceed Active jobs."),
    ("By Source", "Active postings per source before merging duplicates."),
    ("Jooble", "Jooble can only be read as a ranked sample, so a Jooble-only job counts while it was seen in the last "
               "7 days and updated in the last 30. 'Jooble-only jobs' shows how many active jobs rest on Jooble alone. "
               "Jooble salaries are never used."),
]


def _header(ws, headers: list[str]) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = "B2"
    ws.row_dimensions[1].height = 32


def _widths(ws, first: int = 12, rest: int = 14) -> None:
    for i in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(i)].width = first if i == 1 else rest


def build(conn: sqlite3.Connection, path: Path | None = None) -> Path:
    path = Path(path or config.TRACKER_PATH)
    days = [json.loads(r["stats"]) for r in
            conn.execute("SELECT stats FROM daily_stats ORDER BY run_date")]
    wb = Workbook()

    ws = wb.active
    ws.title = "Daily Summary"
    _header(ws, [h for h, _ in SUMMARY_COLUMNS])
    for s in days:
        note = "Baseline (first run)" if s.get("is_baseline") else ""
        if s.get("sources_failed"):
            failed = [x["source"] for x in s.get("source_health", []) if x["status"] != "ok"]
            note = (note + "; " if note else "") + "Failed: " + ", ".join(failed)
        ws.append([note if k == "_note" else s.get(k) for _, k in SUMMARY_COLUMNS])
    _widths(ws, 12, 13)
    ws.column_dimensions[get_column_letter(len(SUMMARY_COLUMNS))].width = 50

    for title, key in BREAKDOWNS:
        ws = wb.create_sheet(title)
        # Columns ordered by the latest day's counts; categories that disappeared stay (0).
        cats: list[str] = []
        for s in reversed(days):
            for k in (s.get(key) or {}):
                if k not in cats:
                    cats.append(k)
        _header(ws, ["Date"] + cats)
        for s in days:
            vals = s.get(key) or {}
            ws.append([s["run_date"]] + [vals.get(c, 0) for c in cats])
        _widths(ws, 12, 16)

    ws = wb.create_sheet("Source Health")
    _header(ws, ["Date", "Source", "Status", "Postings fetched", "Salesforce + India", "Error"])
    for s in days:
        for h in s.get("source_health", []):
            ws.append([s["run_date"], h["source"], h["status"], h["fetched"], h["matched"], h.get("error")])
    _widths(ws, 12, 22)
    ws.column_dimensions["F"].width = 70

    ws = wb.create_sheet("About")
    for k, v in ABOUT:
        ws.append([k, v])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        ws.cell(ws.max_row, 2).alignment = Alignment(wrap_text=True)
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 110

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=path.parent)
    os.close(fd)
    wb.save(tmp)
    os.replace(tmp, path)
    return path
