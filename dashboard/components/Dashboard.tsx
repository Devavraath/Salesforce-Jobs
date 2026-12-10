"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import type { DashboardData, Job } from "@/lib/types";
import { EXPERIENCE_ORDER, SALARY_ORDER, experienceBand, salaryBand, sourceLabel } from "@/lib/types";
import { BarList, ColumnPairs, Legend, LineChart } from "./charts";

type Filters = {
  status: "active" | "gone";
  posted: "all" | "7" | "30" | "90";
  city: string;
  role: string;
  exp: string;
  company: string;
  product: string;
  sourceKind: "all" | "company" | "aggregator";
  mulesoft: "include" | "exclude" | "only";
  salaryOnly: boolean;
  q: string;
};

const EMPTY: Filters = {
  status: "active", posted: "all", city: "", role: "", exp: "", company: "", product: "",
  sourceKind: "all", mulesoft: "include", salaryOnly: false, q: "",
};

const fmt = (n: number) => n.toLocaleString("en-IN");
const isAggregator = (s: string) => s === "adzuna" || s === "jooble";

function countBy(jobs: Job[], key: (j: Job) => string | string[]): Array<[string, number]> {
  const m = new Map<string, number>();
  for (const j of jobs) {
    const k = key(j);
    for (const v of Array.isArray(k) ? (k.length ? k : ["Not stated"]) : [k]) m.set(v, (m.get(v) ?? 0) + 1);
  }
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

function ordered(rows: Array<[string, number]>, order: string[]) {
  const m = new Map(rows);
  return order.filter((k) => m.has(k)).map((k) => [k, m.get(k)!] as [string, number]);
}

function daysAgo(n: number) {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

function median(xs: number[]) {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function expText(j: Job) {
  if (j.expMin === null) return "—";
  const v = j.expMax === null ? `${j.expMin}+ yrs` : j.expMin === j.expMax ? `${j.expMin} yrs` : `${j.expMin}–${j.expMax} yrs`;
  return v;
}
function salText(j: Job) {
  if (j.salaryMinLpa === null) return "—";
  const a = j.salaryMinLpa.toFixed(1).replace(/\.0$/, "");
  const b = (j.salaryMaxLpa ?? j.salaryMinLpa).toFixed(1).replace(/\.0$/, "");
  return a === b ? `₹${a} LPA` : `₹${a}–${b} LPA`;
}

export default function Dashboard({ data }: { data: DashboardData }) {
  const [f, setF] = useState<Filters>(EMPTY);
  const [sort, setSort] = useState<{ key: "posted" | "company" | "exp" | "salary" | "title"; dir: 1 | -1 }>({ key: "posted", dir: -1 });
  const [page, setPage] = useState(0);
  const [tab, setTab] = useState<"jobs" | "sources" | "excluded">("jobs");
  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => { setF((p) => ({ ...p, [k]: v })); setPage(0); };

  const options = useMemo(() => {
    const active = data.jobs;
    return {
      cities: countBy(active, (j) => [...j.cities, ...(j.isRemote ? ["Remote"] : [])]).map(([k]) => k).filter((k) => k !== "Not stated").sort(),
      roles: countBy(active, (j) => j.role).map(([k]) => k).sort(),
      companies: countBy(active, (j) => j.company).map(([k]) => k).sort((a, b) => a.localeCompare(b)),
      products: countBy(active, (j) => j.products).map(([k]) => k).filter((k) => k !== "Not stated").sort(),
    };
  }, [data.jobs]);

  const filtered = useMemo(() => {
    const q = f.q.trim().toLowerCase();
    const since = f.posted === "all" ? null : daysAgo(Number(f.posted));
    return data.jobs.filter((j) => {
      if (j.status !== f.status) return false;
      if (since && (j.postedDate ?? j.firstSeen) < since) return false;
      if (f.city && !(j.cities.includes(f.city) || (f.city === "Remote" && j.isRemote))) return false;
      if (f.role && j.role !== f.role) return false;
      if (f.exp && experienceBand(j.expMin) !== f.exp) return false;
      if (f.company && j.company !== f.company) return false;
      if (f.product && !j.products.includes(f.product)) return false;
      if (f.sourceKind === "company" && isAggregator(j.source)) return false;
      if (f.sourceKind === "aggregator" && !isAggregator(j.source)) return false;
      if (f.mulesoft === "exclude" && j.isMulesoft) return false;
      if (f.mulesoft === "only" && !j.isMulesoft) return false;
      if (f.salaryOnly && j.salaryMinLpa === null) return false;
      if (q && !`${j.title} ${j.company} ${j.cities.join(" ")}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [data.jobs, f]);

  const sorted = useMemo(() => {
    const val = (j: Job): string | number => {
      switch (sort.key) {
        case "posted": return j.postedDate ?? j.firstSeen;
        case "company": return j.company.toLowerCase();
        case "title": return j.title.toLowerCase();
        case "exp": return j.expMin ?? -1;
        case "salary": return j.salaryMinLpa ?? -1;
      }
    };
    return [...filtered].sort((a, b) => (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : 0) * sort.dir);
  }, [filtered, sort]);

  const days = data.days;
  const latest = days.at(-1);
  const dates = days.map((d) => d.run_date);
  const salaries = filtered.filter((j) => j.salaryMinLpa !== null).map((j) => (j.salaryMinLpa! + (j.salaryMaxLpa ?? j.salaryMinLpa!)) / 2);
  const med = median(salaries);
  const withExp = filtered.filter((j) => j.expMin !== null).length;
  const failed = data.health.filter((h) => h.status !== "ok");
  const anyFilter = JSON.stringify({ ...f, status: "active" }) !== JSON.stringify(EMPTY);

  const PAGE = 50;
  const pageRows = sorted.slice(page * PAGE, page * PAGE + PAGE);
  const sortBtn = (key: typeof sort.key, label: string) => (
    <button type="button" className="th-btn" onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : key === "company" || key === "title" ? 1 : -1 }))}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
    </button>
  );

  return (
    <main className="page viz-root">
      <nav className="topnav"><span aria-current="page">Dashboard</span><Link href="/tracker/">Daily tracker</Link></nav>
      <header className="masthead">
        <div>
          <h1>Salesforce jobs in India</h1>
          <p className="sub">
            Updated {data.lastRun ? new Date(data.lastRun.finished_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }) : "—"}
            {" · "}{data.health.length - failed.length} of {data.health.length} sources OK
            {failed.length > 0 && <span className="warn-inline"> · ⚠ {failed.length} failed: {failed.map((h) => sourceLabel(h.source)).join(", ")}</span>}
          </p>
        </div>
        <p className="coverage">
          Free sources only: Adzuna, Jooble (a ranked sample; its jobs expire 7 days after last seen) and the career sites of tracked companies. Naukri and LinkedIn aren't covered,
          so treat totals as a sample of the market. Trends are more reliable than absolute numbers.
        </p>
      </header>

      {/* ---------- Market trend (unfiltered: from the daily tracker) ---------- */}
      <section className="tiles">
        <div className="tile hero">
          <div className="tile-label">Active jobs</div>
          <div className="tile-value">{latest ? fmt(latest.active_jobs) : "—"}</div>
          <div className="tile-delta">
            {latest?.net_change == null ? "Baseline run" : `${latest.net_change >= 0 ? "▲ +" : "▼ "}${fmt(latest.net_change)} vs previous run`}
          </div>
        </div>
        <div className="tile"><div className="tile-label">New today</div><div className="tile-value">{latest ? (latest.is_baseline ? "—" : fmt(latest.new_jobs)) : "—"}</div><div className="tile-delta">{latest?.is_baseline ? "First run is the baseline" : "First seen in today's run"}</div></div>
        <div className="tile"><div className="tile-label">Gone today</div><div className="tile-value">{latest ? fmt(latest.gone_jobs) : "—"}</div><div className="tile-delta">Missing 2 runs in a row</div></div>
        <div className="tile"><div className="tile-label">Median posted salary</div><div className="tile-value">{latest?.median_salary_lpa != null ? `₹${latest.median_salary_lpa} LPA` : "—"}</div><div className="tile-delta">{latest ? `${fmt(latest.jobs_with_posted_salary)} of ${fmt(latest.active_jobs)} jobs state a salary` : ""}</div></div>
      </section>

      <section className="grid2">
        <div className="card">
          <h2>Active jobs over time</h2>
          <LineChart dates={dates} series={[{ name: "Active jobs", color: "var(--series-1)", values: days.map((d) => d.active_jobs) }]} />
        </div>
        <div className="card">
          <h2>New vs gone per day</h2>
          <Legend items={[{ name: "New", color: "var(--series-1)" }, { name: "Gone", color: "var(--series-2)" }]} />
          <ColumnPairs dates={dates} skipFirst={days[0]?.is_baseline}
            a={{ name: "New", color: "var(--series-1)", values: days.map((d) => d.new_jobs) }}
            b={{ name: "Gone", color: "var(--series-2)", values: days.map((d) => d.gone_jobs) }} />
        </div>
      </section>

      {/* ---------- Filters scope everything below ---------- */}
      <section className="filters" aria-label="Filters">
        <select value={f.posted} onChange={(e) => set("posted", e.target.value as Filters["posted"])} aria-label="Posted within">
          <option value="all">Posted: any time</option>
          <option value="7">Last 7 days</option>
          <option value="30">Last 30 days</option>
          <option value="90">Last 90 days</option>
        </select>
        <select value={f.status} onChange={(e) => set("status", e.target.value as Filters["status"])} aria-label="Status">
          <option value="active">Open jobs</option>
          <option value="gone">Closed in last 30 days</option>
        </select>
        <select value={f.city} onChange={(e) => set("city", e.target.value)} aria-label="City">
          <option value="">All cities</option>
          {options.cities.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={f.role} onChange={(e) => set("role", e.target.value)} aria-label="Role">
          <option value="">All roles</option>
          {options.roles.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={f.exp} onChange={(e) => set("exp", e.target.value)} aria-label="Experience">
          <option value="">Any experience</option>
          {EXPERIENCE_ORDER.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={f.company} onChange={(e) => set("company", e.target.value)} aria-label="Company">
          <option value="">All companies</option>
          {options.companies.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={f.product} onChange={(e) => set("product", e.target.value)} aria-label="Product">
          <option value="">All products</option>
          {options.products.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={f.sourceKind} onChange={(e) => set("sourceKind", e.target.value as Filters["sourceKind"])} aria-label="Source type">
          <option value="all">All sources</option>
          <option value="company">Company career sites</option>
          <option value="aggregator">Job boards (Adzuna, Jooble)</option>
        </select>
        <select value={f.mulesoft} onChange={(e) => set("mulesoft", e.target.value as Filters["mulesoft"])} aria-label="MuleSoft">
          <option value="include">Incl. MuleSoft-only</option>
          <option value="exclude">Excl. MuleSoft-only</option>
          <option value="only">MuleSoft-only</option>
        </select>
        <label className="check"><input type="checkbox" checked={f.salaryOnly} onChange={(e) => set("salaryOnly", e.target.checked)} /> Salary stated</label>
        <input className="search" type="search" placeholder="Search title, company, city" value={f.q} onChange={(e) => set("q", e.target.value)} />
        {anyFilter && <button type="button" className="reset" onClick={() => { setF({ ...EMPTY, status: f.status }); setPage(0); }}>Reset</button>}
      </section>

      <section className="tiles small">
        <div className="tile"><div className="tile-label">{f.status === "active" ? "Matching open jobs" : "Matching closed jobs"}</div><div className="tile-value">{fmt(filtered.length)}</div></div>
        <div className="tile"><div className="tile-label">Median posted salary</div><div className="tile-value">{med !== null ? `₹${med.toFixed(1)} LPA` : "—"}</div><div className="tile-delta">{fmt(salaries.length)} of {fmt(filtered.length)} state a salary</div></div>
        <div className="tile"><div className="tile-label">Experience stated</div><div className="tile-value">{filtered.length ? `${Math.round((withExp / filtered.length) * 100)}%` : "—"}</div><div className="tile-delta">{fmt(withExp)} jobs</div></div>
        <div className="tile"><div className="tile-label">Remote</div><div className="tile-value">{fmt(filtered.filter((j) => j.isRemote).length)}</div></div>
      </section>

      <section className="grid3">
        <div className="card"><h2>By role</h2><BarList rows={countBy(filtered, (j) => j.role)} onSelect={(v) => set("role", v)} selected={f.role} /></div>
        <div className="card"><h2>By city</h2><p className="note">Multi-city jobs count in each city</p><BarList rows={countBy(filtered, (j) => [...j.cities, ...(j.isRemote ? ["Remote"] : [])])} onSelect={(v) => set("city", v === "Not stated" ? "" : v)} selected={f.city} /></div>
        <div className="card"><h2>By experience required</h2><BarList ordinal rows={ordered(countBy(filtered, (j) => experienceBand(j.expMin)), EXPERIENCE_ORDER)} max={10} onSelect={(v) => set("exp", v)} selected={f.exp} /></div>
        <div className="card"><h2>Top companies</h2><BarList rows={countBy(filtered, (j) => j.company)} max={15} onSelect={(v) => set("company", v)} selected={f.company} /></div>
        <div className="card"><h2>By product / cloud</h2><p className="note">A job can mention several products</p><BarList rows={countBy(filtered, (j) => j.products)} max={15} onSelect={(v) => set("product", v === "Not stated" ? "" : v)} selected={f.product} /></div>
        <div className="card"><h2>Posted salary (midpoint)</h2><p className="note">Only jobs whose employer states a salary</p><BarList ordinal rows={ordered(countBy(filtered.filter((j) => j.salaryMinLpa !== null), (j) => salaryBand((j.salaryMinLpa! + (j.salaryMaxLpa ?? j.salaryMinLpa!)) / 2)), SALARY_ORDER)} /></div>
      </section>

      <nav className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "jobs"} onClick={() => setTab("jobs")}>Jobs ({fmt(filtered.length)})</button>
        <button role="tab" aria-selected={tab === "sources"} onClick={() => setTab("sources")}>Source health</button>
        <button role="tab" aria-selected={tab === "excluded"} onClick={() => setTab("excluded")}>Excluded postings ({fmt(data.rejected.length)})</button>
      </nav>

      {tab === "jobs" && (
        <section className="card">
          <div className="tablewrap">
            <table className="jobs">
              <thead>
                <tr>
                  <th>{sortBtn("title", "Title")}</th>
                  <th>{sortBtn("company", "Company")}</th>
                  <th>Location</th>
                  <th className="num">{sortBtn("exp", "Experience")}</th>
                  <th className="num">{sortBtn("salary", "Salary")}</th>
                  <th>{sortBtn("posted", "Posted")}</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {pageRows.map((j) => (
                  <tr key={j.id}>
                    <td>
                      <a href={j.url} target="_blank" rel="noopener noreferrer">{j.title}</a>
                      <div className="meta">{j.role}{j.products.length ? ` · ${j.products.join(", ")}` : ""}{j.isMulesoft ? " · MuleSoft-only" : ""}</div>
                    </td>
                    <td>{j.company}{j.isSalesforceInc && <span className="pill">Salesforce Inc.</span>}</td>
                    <td>{[...j.cities, ...(j.isRemote ? ["Remote"] : [])].join(", ") || "India"}</td>
                    <td className="num" title={j.expMethod === "parsed" ? "Read from the job text" : j.expMethod === "structured" ? "Stated by the source" : ""}>{expText(j)}</td>
                    <td className="num">{salText(j)}</td>
                    <td className="nowrap" title={j.postedDateExact ? "" : "Approximate (site shows e.g. 'Posted 3 days ago')"}>
                      {j.postedDate ?? `seen ${j.firstSeen}`}{j.postedDate && !j.postedDateExact ? " ≈" : ""}
                      {j.status === "gone" && <div className="meta">closed {j.goneDate}</div>}
                    </td>
                    <td>
                      {j.sources.map((s) => (
                        <div key={s} className="meta">
                          {s === "adzuna" ? <a href="https://www.adzuna.in" target="_blank" rel="noopener noreferrer">Jobs by Adzuna</a> : sourceLabel(s)}
                        </div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {sorted.length > PAGE && (
            <div className="pager">
              <button disabled={page === 0} onClick={() => setPage(page - 1)}>← Prev</button>
              <span>{page * PAGE + 1}–{Math.min(sorted.length, (page + 1) * PAGE)} of {fmt(sorted.length)}</span>
              <button disabled={(page + 1) * PAGE >= sorted.length} onClick={() => setPage(page + 1)}>Next →</button>
            </div>
          )}
        </section>
      )}

      {tab === "sources" && (
        <section className="card">
          <p className="note">Latest run. A failed source keeps its jobs unchanged; they're never marked gone because of a failure.</p>
          <table className="jobs">
            <thead><tr><th>Source</th><th>Status</th><th className="num">Postings fetched</th><th className="num">Salesforce + India</th><th>Excluded (reason: count)</th><th>Error</th></tr></thead>
            <tbody>
              {data.health.map((h) => (
                <tr key={h.source}>
                  <td>{sourceLabel(h.source)}</td>
                  <td>{h.status === "ok" ? "✓ OK" : "⚠ Failed"}</td>
                  <td className="num">{fmt(h.fetched)}</td>
                  <td className="num">{fmt(h.matched)}</td>
                  <td className="meta">{Object.entries(JSON.parse(h.rejected || "{}") as Record<string, number>).map(([k, v]) => `${k}: ${v}`).join(", ")}</td>
                  <td className="meta">{h.error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === "excluded" && (
        <section className="card">
          <p className="note">
            Postings the sources returned that weren't counted, with the reason, so the Salesforce filter can be checked.
            Reasons: <b>crm-mention-only</b> (a sales/HR role that just uses Salesforce), <b>no-tech-skills</b>,{" "}
            <b>no-salesforce-signal</b>, <b>minor-mention</b> (Salesforce named once in a list of other platforms),{" "}
            <b>business-role-in-sf-practice</b>, <b>not-india</b>, <b>tableau-or-slack-only</b>.
          </p>
          <div className="tablewrap">
            <table className="jobs">
              <thead><tr><th>Reason</th><th>Title</th><th>Company</th><th>Source</th></tr></thead>
              <tbody>
                {data.rejected.slice(0, 500).map((r, i) => (
                  <tr key={i}>
                    <td className="meta">{r.reason}</td>
                    <td>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title}</td>
                    <td>{r.company}</td>
                    <td className="meta">{sourceLabel(r.source)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}
