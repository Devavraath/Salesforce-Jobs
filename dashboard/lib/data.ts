import "server-only";
import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { DashboardData, Job, DayStats, SourceHealth, Rejected } from "./types";

// node:sqlite returns null-prototype rows; React Server Components need plain objects.
const plain = <T,>(r: unknown): T => ({ ...(r as object) }) as T;

const DB_PATH = process.env.SFJOBS_DB ?? path.resolve(/*turbopackIgnore: true*/ process.cwd(), "..", "data", "jobs.db");

export function loadDashboard(): DashboardData | null {
  if (!fs.existsSync(/*turbopackIgnore: true*/ DB_PATH)) return null;
  const db = new DatabaseSync(/*turbopackIgnore: true*/ DB_PATH);
  try {
    const hasJobs = db.prepare("SELECT name FROM sqlite_master WHERE type='view' AND name='jobs'").get();
    if (!hasJobs) return null;

    const lastRun = db.prepare(
      "SELECT id, run_date, started_at, finished_at, status FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
    ).get() as DashboardData["lastRun"] | undefined;

    // Active jobs + jobs that closed in the last 30 days (for the "recently gone" view).
    const jobs = db.prepare(`
      SELECT job_id, canonical_source, sources, n_sources, company, title, url, cities, region,
             is_remote, is_hybrid, posted_date, posted_date_exact, exp_min, exp_max, exp_method,
             salary_min_inr, salary_max_inr, salary_method, employment_type, role, seniority,
             products, is_mulesoft, is_salesforce_inc, match_reason, first_seen, last_seen,
             status, gone_date
      FROM jobs
      WHERE status='active' OR gone_date >= date('now', '-30 days')
    `).all() as unknown as Array<Record<string, unknown>>;

    const days = (db.prepare("SELECT stats FROM daily_stats ORDER BY run_date").all() as Array<{ stats: string }>)
      .map((r) => JSON.parse(r.stats) as DayStats);

    const health = lastRun
      ? (db.prepare(
          "SELECT source, status, fetched, matched, rejected, error FROM source_runs WHERE run_id=? ORDER BY status DESC, source"
        ).all(lastRun.id) as unknown as SourceHealth[])
      : [];

    const rejected = lastRun
      ? (db.prepare(
          "SELECT source, company, title, url, reason FROM rejected_postings WHERE run_date=? ORDER BY reason, company LIMIT 2000"
        ).all(lastRun.run_date) as unknown as Rejected[])
      : [];

    return {
      lastRun: lastRun ? plain<NonNullable<DashboardData["lastRun"]>>(lastRun) : null,
      jobs: jobs.map(toJob),
      days,
      health: health.map((h) => plain<SourceHealth>(h)),
      rejected: rejected.map((r) => plain<Rejected>(r)),
    };
  } finally {
    db.close();
  }
}

function toJob(r: Record<string, unknown>): Job {
  return {
    id: String(r.job_id),
    source: String(r.canonical_source),
    sources: String(r.sources ?? "").split(",").filter(Boolean),
    company: String(r.company ?? ""),
    title: String(r.title ?? ""),
    url: String(r.url ?? ""),
    cities: JSON.parse(String(r.cities ?? "[]")),
    isRemote: r.is_remote === 1,
    isHybrid: r.is_hybrid === 1,
    postedDate: (r.posted_date as string) ?? null,
    postedDateExact: r.posted_date_exact === 1,
    expMin: (r.exp_min as number) ?? null,
    expMax: (r.exp_max as number) ?? null,
    expMethod: (r.exp_method as string) ?? null,
    salaryMinLpa: r.salary_min_inr ? Number(r.salary_min_inr) / 100000 : null,
    salaryMaxLpa: r.salary_max_inr ? Number(r.salary_max_inr) / 100000 : null,
    salaryMethod: (r.salary_method as string) ?? null,
    role: String(r.role ?? "Other"),
    seniority: String(r.seniority ?? "Mid"),
    products: JSON.parse(String(r.products ?? "[]")),
    isMulesoft: r.is_mulesoft === 1,
    isSalesforceInc: r.is_salesforce_inc === 1,
    firstSeen: String(r.first_seen),
    lastSeen: String(r.last_seen),
    status: r.status === "active" ? "active" : "gone",
    goneDate: (r.gone_date as string) ?? null,
  };
}
