import "server-only";
import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

const ROOT = path.resolve(/*turbopackIgnore: true*/ process.cwd(), "..");
const DB_PATH = process.env.SFJOBS_DB ?? path.join(ROOT, "data", "jobs.db");
export const TRACKER_PATH = process.env.SFJOBS_TRACKER ?? path.join(ROOT, "tracker", "salesforce_jobs_tracker.xlsx");

export type FullDay = Record<string, unknown> & {
  run_date: string;
  is_baseline: boolean;
  active_jobs: number;
  new_jobs: number;
  gone_jobs: number;
  net_change: number | null;
  source_health: Array<{ source: string; status: string; fetched: number; matched: number; error: string | null }>;
};

export type TrackerData = {
  days: FullDay[];
  postedByWeek: Array<[string, number]>; // currently open jobs grouped by week posted
  undatedOpen: number;
};

export function loadTracker(): TrackerData | null {
  if (!fs.existsSync(/*turbopackIgnore: true*/ DB_PATH)) return null;
  const db = new DatabaseSync(/*turbopackIgnore: true*/ DB_PATH);
  try {
    const ok = db.prepare("SELECT name FROM sqlite_master WHERE type='view' AND name='jobs'").get();
    if (!ok) return null;
    const days = (db.prepare("SELECT stats FROM daily_stats ORDER BY run_date").all() as Array<{ stats: string }>)
      .map((r) => JSON.parse(r.stats) as FullDay);
    // Week starting Monday, for currently-open jobs with an exact posted date.
    const rows = db.prepare(`
      SELECT date(posted_date, '-' || ((CAST(strftime('%w', posted_date) AS INTEGER) + 6) % 7) || ' days') AS wk,
             COUNT(*) AS n
      FROM jobs WHERE status='active' AND posted_date IS NOT NULL AND posted_date_exact=1
      GROUP BY wk ORDER BY wk
    `).all() as Array<{ wk: string; n: number }>;
    const undated = db.prepare(
      "SELECT COUNT(*) AS n FROM jobs WHERE status='active' AND (posted_date IS NULL OR posted_date_exact=0)"
    ).get() as { n: number };
    return { days, postedByWeek: rows.map((r) => [r.wk, r.n]), undatedOpen: undated.n };
  } finally {
    db.close();
  }
}
