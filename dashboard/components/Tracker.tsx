"use client";

import { useMemo, useState } from "react";
import type { TrackerData } from "@/lib/tracker";
import { Columns, Legend, LineChart } from "./charts";

const fmt = (n: unknown) => (typeof n === "number" ? n.toLocaleString("en-IN") : n == null ? "—" : String(n));

const SUMMARY: Array<[string, string]> = [
  ["Date", "run_date"],
  ["Active jobs", "active_jobs"],
  ["New", "new_jobs"],
  ["Gone", "gone_jobs"],
  ["Net change", "net_change"],
  ["Posted last 7 days", "posted_last_7_days"],
  ["Salesforce Inc.", "salesforce_inc_jobs"],
  ["MuleSoft-only", "mulesoft_tagged_jobs"],
  ["Remote", "remote_jobs"],
  ["With posted salary", "jobs_with_posted_salary"],
  ["Median salary (LPA)", "median_salary_lpa"],
  ["Experience stated", "jobs_with_experience"],
  ["On 2+ sources", "multi_source_jobs"],
  ["Jooble-only", "jooble_only_jobs"],
];

const BREAKDOWNS: Array<[string, string]> = [
  ["Role", "by_role"],
  ["City", "by_city"],
  ["Experience", "by_experience"],
  ["Seniority", "by_seniority"],
  ["Product", "by_product"],
  ["Company", "by_company"],
  ["Source (postings)", "by_source_active_postings"],
];

// Categorical slots 1-4 (validated order). Text never uses these colors.
const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];

export default function Tracker({ data }: { data: TrackerData }) {
  const { days } = data;
  const [bd, setBd] = useState("by_role");
  const dates = days.map((d) => d.run_date);
  const first = days[0];
  const latest = days.at(-1)!;

  const breakdown = useMemo(() => {
    const latestVals = (latest[bd] as Record<string, number>) ?? {};
    const cats: string[] = Object.keys(latestVals);
    for (const d of days) for (const k of Object.keys((d[bd] as Record<string, number>) ?? {})) if (!cats.includes(k)) cats.push(k);
    return { cats, top: cats.slice(0, 4) };
  }, [days, latest, bd]);

  return (
    <>
      <header className="masthead">
        <div>
          <h1>Daily tracker</h1>
          <p className="sub">
            One row per daily run, from {first.run_date} to {latest.run_date} ({days.length} run{days.length === 1 ? "" : "s"}).
            Rows are written only by the daily collection run.
          </p>
        </div>
        <a className="button" href={`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/tracker.xlsx`} download>Download Excel</a>
      </header>

      <p className="callout">
        <b>Why no earlier dates:</b> the sources only list jobs that are open now. Jobs that opened and closed before{" "}
        {first.run_date} can&rsquo;t be recovered, so a back-filled history would undercount every past day and show false growth.
        The tracker starts with the first run{first.is_baseline ? " (a baseline: all its jobs count as new)" : ""}.
      </p>

      <section className="card">
        <h2>Active jobs per run</h2>
        <LineChart dates={dates} series={[{ name: "Active jobs", color: "var(--series-1)", values: days.map((d) => d.active_jobs) }]} />
      </section>

      <section className="card">
        <h2>Daily summary</h2>
        <div className="tablewrap">
          <table className="jobs">
            <thead>
              <tr>{SUMMARY.map(([h]) => <th key={h} className={h === "Date" ? "" : "num"}>{h}</th>)}<th>Sources</th></tr>
            </thead>
            <tbody>
              {[...days].reverse().map((d) => {
                const failed = d.source_health.filter((s) => s.status !== "ok");
                return (
                  <tr key={d.run_date}>
                    {SUMMARY.map(([h, k]) => (
                      <td key={k} className={h === "Date" ? "nowrap" : "num"}>
                        {k === "new_jobs" && d.is_baseline ? "baseline" : k === "net_change" && typeof d[k] === "number" && (d[k] as number) > 0 ? `+${fmt(d[k])}` : fmt(d[k])}
                      </td>
                    ))}
                    <td className="meta nowrap">
                      {d.source_health.length - failed.length}/{d.source_health.length} OK
                      {failed.length > 0 && <> · ⚠ failed: {failed.map((s) => s.source).join(", ")}</>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Breakdown over time</h2>
          <select value={bd} onChange={(e) => setBd(e.target.value)} aria-label="Breakdown">
            {BREAKDOWNS.map(([label, key]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </div>
        <p className="note">Top 4 categories (by latest run) charted; every category is in the table.</p>
        {breakdown.top.length > 1 && (
          <Legend items={breakdown.top.map((c, i) => ({ name: c, color: SERIES[i], kind: "line" as const }))} />
        )}
        <LineChart
          dates={dates}
          series={breakdown.top.map((c, i) => ({
            name: c,
            color: SERIES[i],
            values: days.map((d) => ((d[bd] as Record<string, number>) ?? {})[c] ?? 0),
          }))}
        />
        <div className="tablewrap">
          <table className="jobs">
            <thead><tr><th>Date</th>{breakdown.cats.map((c) => <th key={c} className="num">{c}</th>)}</tr></thead>
            <tbody>
              {[...days].reverse().map((d) => (
                <tr key={d.run_date}>
                  <td className="nowrap">{d.run_date}</td>
                  {breakdown.cats.map((c) => <td key={c} className="num">{fmt(((d[bd] as Record<string, number>) ?? {})[c] ?? 0)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2>Currently open jobs, by week posted</h2>
        <p className="note">
          This is <b>not</b> a history of the market. It counts only jobs open today, grouped by the week the employer posted
          them. Jobs that already closed aren&rsquo;t included, so older weeks are always undercounted.
          {data.undatedOpen > 0 && <> {fmt(data.undatedOpen)} open jobs have no exact posted date and are left out.</>}
        </p>
        <Columns
          labels={data.postedByWeek.slice(-26).map(([w]) => w)}
          values={data.postedByWeek.slice(-26).map(([, n]) => n)}
          name="Open jobs posted that week"
        />
      </section>
    </>
  );
}
