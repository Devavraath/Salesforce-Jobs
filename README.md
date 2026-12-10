# Salesforce jobs in India: daily tracker and dashboard

Every day at 8:00 AM IST, a GitHub Actions run gathers Salesforce-skill job postings in India
from free sources. It stores them in a SQLite database and updates an Excel tracker, then
publishes the dashboard to GitHub Pages.

## How it runs online

- **Schedule:** `.github/workflows/daily.yml` runs at 02:30 UTC (08:00 IST). To run it now, use
  Actions → Daily run → Run workflow. A push to `main` only rebuilds the site; it makes no API calls.
- **Data:** `jobs.db` and the Excel tracker live on the `data` branch. That branch holds a single
  commit that each run replaces, so the repo doesn't grow. The database keeps the full history.
- **API keys:** stored as repository secrets (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `JOOBLE_API_KEY`),
  never in the code.
- **Logs:** each run's log is attached to the run on the Actions tab for 30 days.
- The online database is the one that counts. A run on your Mac only updates your local copy.

## Running locally (optional)

```sh
./scripts/run-daily.sh                          # a collection run into local data/ (about 15 minutes)
cd dashboard && npm run dev                     # dashboard at http://localhost:3000, reads data/jobs.db
```

- **Dashboard** (`/`): current open jobs with filters (posted date, city, role, experience, company,
  product, source, MuleSoft, salary), breakdowns, the job list, source health, and excluded postings.
- **Daily tracker** (`/tracker`): one row per daily run (active, new, gone, net change, breakdowns)
  and an Excel download. The same workbook is at `tracker/salesforce_jobs_tracker.xlsx`.
- Logs: `logs/run-YYYY-MM-DD.log`.

## Local setup (once)

```sh
cp .env.example .env                 # then add your keys (the file is git-ignored)
cd collector && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cd ..
cd dashboard && npm install && cd ..
```

The daily schedule runs on GitHub, so the Mac launchd job (`scripts/install-schedule.sh`) is no longer needed.

## Where the data comes from

| Kind | Sources |
|---|---|
| Job boards | Adzuna India (key in `.env`), Jooble India (key in `.env`, `in.jooble.org`) |
| Company career sites | configured in `collector/companies/*.json` (Workday, Greenhouse, Lever, Ashby, Oracle, SuccessFactors, RippleHire, Zwayam, Keka, Rippling and some custom pages) |

**Not covered:** Naukri and LinkedIn have no free API. PwC, Infosys, TCS, Cognizant and Deloitte USI
block automated access, and this project doesn't get around bot protection. Their jobs only appear
when a job board carries them. Treat totals as a sample of the market. Trends are more reliable than
absolute numbers.

The fetcher identifies itself honestly (`sfjobs-dashboard/1.0`), waits 1 second between requests,
and skips any detail page it has already stored.

## Accuracy rules

- **What counts as a Salesforce job:** the title names Salesforce or one of its products, or the
  description asks for hands-on platform skills (Apex, LWC, SOQL, Salesforce admin, developer,
  consultant or architect work, and so on). Sales, HR and finance roles that only *use* Salesforce
  CRM are excluded. MuleSoft roles are included and tagged. Tableau-only and Slack-only roles are
  excluded. Salesforce Inc.'s own postings go through the same filter. Every rejected posting and
  its reason appear on the dashboard's "Excluded postings" tab.
- **Company boilerplate** (paragraphs repeated in at least half of a source's postings) is removed
  before classifying, so a company blurb can't tag every job with a product.
- **Gone:** a posting is closed once it's missing from **2 consecutive successful runs** of its source.
  A failed source run never closes anything. When a job appears on a company career site, that
  site's status decides.
- **Duplicates:** postings from different sources with the same company, the same normalized title and
  an overlapping city, posted within 30 days of each other, count as one job. The company-site
  version's data is used. Postings from the same source are never merged.
- **Salary:** employer-stated only. Adzuna's predicted salaries are discarded.
- **Experience:** structured fields from the source are used first. Otherwise it's read from the
  text: a value in the title wins, and in the description the largest stated minimum is used (the
  overall requirement). Each job records which method was used.
- **Posted date:** shown as approximate (≈) when the site only gives relative text such as "Posted 3 days ago".
- **History:** the tracker starts at the first run. Earlier history can't be rebuilt accurately because
  sources only list open jobs.

## Layout

```
collector/            Python fetcher (sfjobs package, tests, companies/*.json)
dashboard/            Next.js dashboard, exported as a static site (reads data/jobs.db at build time)
.github/workflows/    daily run: collect, save data, build and deploy to GitHub Pages
data/jobs.db          SQLite database (git-ignored on main; stored on the data branch)
tracker/*.xlsx        Excel tracker, rebuilt from the DB after each run (stored on the data branch)
scripts/              run-daily.sh, install-schedule.sh, uninstall-schedule.sh
launchd/              launchd plist template
```

Tests: `cd collector && .venv/bin/python -m pytest -q`
