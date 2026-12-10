export type Job = {
  id: string;
  source: string;
  sources: string[];
  company: string;
  title: string;
  url: string;
  cities: string[];
  isRemote: boolean;
  isHybrid: boolean;
  postedDate: string | null;
  postedDateExact: boolean;
  expMin: number | null;
  expMax: number | null;
  expMethod: string | null;
  salaryMinLpa: number | null;
  salaryMaxLpa: number | null;
  salaryMethod: string | null;
  role: string;
  seniority: string;
  products: string[];
  isMulesoft: boolean;
  isSalesforceInc: boolean;
  firstSeen: string;
  lastSeen: string;
  status: "active" | "gone";
  goneDate: string | null;
};

export type DayStats = {
  run_date: string;
  is_baseline: boolean;
  active_jobs: number;
  new_jobs: number;
  gone_jobs: number;
  net_change: number | null;
  sources_ok: number;
  sources_failed: number;
  jobs_with_posted_salary: number;
  median_salary_lpa: number | null;
};

export type SourceHealth = {
  source: string;
  status: string;
  fetched: number;
  matched: number;
  rejected: string | null;
  error: string | null;
};

export type Rejected = { source: string; company: string; title: string; url: string; reason: string };

export type DashboardData = {
  lastRun: { id: number; run_date: string; started_at: string; finished_at: string; status: string } | null;
  jobs: Job[];
  days: DayStats[];
  health: SourceHealth[];
  rejected: Rejected[];
};

export function experienceBand(expMin: number | null): string {
  if (expMin === null) return "Not stated";
  if (expMin < 2) return "0-2 yrs";
  if (expMin < 5) return "2-5 yrs";
  if (expMin < 8) return "5-8 yrs";
  if (expMin < 12) return "8-12 yrs";
  return "12+ yrs";
}
export const EXPERIENCE_ORDER = ["0-2 yrs", "2-5 yrs", "5-8 yrs", "8-12 yrs", "12+ yrs", "Not stated"];

export function salaryBand(lpa: number | null): string {
  if (lpa === null) return "Not stated";
  if (lpa < 5) return "< 5 LPA";
  if (lpa < 10) return "5-10 LPA";
  if (lpa < 20) return "10-20 LPA";
  if (lpa < 35) return "20-35 LPA";
  return "35+ LPA";
}
export const SALARY_ORDER = ["< 5 LPA", "5-10 LPA", "10-20 LPA", "20-35 LPA", "35+ LPA"];

export function sourceLabel(source: string): string {
  if (source === "adzuna") return "Adzuna";
  if (source === "jooble") return "Jooble";
  const [platform, key] = source.split(":");
  return key ? `${key} careers (${platform})` : source;
}
