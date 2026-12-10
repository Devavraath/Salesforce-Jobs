"""Salesforce partner / ISV career sites, plus the Jooble aggregator.

Company adapters are configured in collector/companies/partners.json and follow
the ats.py `_Configured` pattern. These sites list ALL of the employer's jobs;
every India posting is returned and the shared classifier decides what counts.

Accuracy rules (see base.Source): fetch() returns every current India posting
or raises FetchError. If a page's expected structure is missing we raise
instead of returning an empty list (an empty list would close every job).
Experience is set only from structured fields (an "experience" column/field);
salary only when the employer states and displays it.

Jooble
------
POST {JOOBLE_ENDPOINT} with JSON {"keywords", "location": "India", "page", "ResultOnPage"}.
JOOBLE_ENDPOINT defaults to https://in.jooble.org/api/{key} (an India key gets 403
from https://jooble.org/api/{key}); "{key}" is replaced by JOOBLE_API_KEY.
JOOBLE_MAX_REQUESTS (default 50) caps requests per run; the free plan allows
100 requests/day per key.

Jooble cannot be fetched completely: its search is loose (totalCount ~73,000 for
"salesforce" in India) and it serves only about the first 1,100 results of any
query (pages past ~11 x 100 come back empty). So the Jooble class declares
`complete = False`: its result set is a relevance-ranked sample, and the "gone
after missing from 2 runs" rule must NOT be applied to it (rank churn would
close live jobs). Until the orchestrator honours `complete`, fetch() refuses to
run (raises FetchError) unless the caller sets `allow_incomplete = True`.
Jooble salary strings are not used (many are clearly wrong, e.g. "Rs 1.5 - 3.5
lakhs p.a." for a Salesforce Technical Architect); the raw text goes in extra.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from .. import config
from ..http import FetchError, Http
from ..models import RawPosting
from ..normalize import parse_locations
from .ats import _Configured, _india
from .base import Source, html_to_text, parse_iso_date

_HTML_HEADERS = {"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _get_html(http: Http, url: str) -> str:
    return http.request("GET", url, headers=_HTML_HEADERS).text


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def _in_india(locations: list[str]) -> bool | None:
    return parse_locations(locations)["in_india"]


_US_STATE = re.compile(r",\s*[A-Z]{2}\b\.?\s*$")   # "Phoenix, AZ", "Palo Alto,CA."


def _foreign(locations: list[str]) -> bool:
    """True when the locations clearly point outside India (non-India rows are dropped)."""
    ind = _in_india(locations)
    if ind is True:
        return False
    return ind is False or any(_US_STATE.search(l or "") for l in locations)


def _jsonld(html: str) -> list[dict]:
    """All JSON-LD objects in a page (@graph flattened). Bad blocks are skipped."""
    out: list[dict] = []
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
        raw = m.group(1).strip()
        try:   # raw_decode tolerates trailing junk (e.g. Cyntexa's extra closing brace)
            data, _ = json.JSONDecoder(strict=False).raw_decode(raw)
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        for it in items:
            if isinstance(it, dict):
                out.extend(g for g in it.get("@graph", [it]) if isinstance(g, dict))
    return out


def _jobposting(html: str) -> dict | None:
    for it in _jsonld(html):
        t = it.get("@type")
        types = t if isinstance(t, list) else [t]
        if any(str(x).replace(" ", "").lower() == "jobposting" for x in types):
            return it
    return None


_N = r"(\d{1,2}(?:\.\d+)?)"
_UNIT = r"(months?|mos?|years?|yrs?|yeras?|yr)?"
_EXP_RANGE = re.compile(rf"^\s*{_N}\s*{_UNIT}\s*\+?\s*(?:-|–|—|to)\s*{_N}\s*\+?\s*{_UNIT}\s*(\+)?(.*)$", re.I)
_EXP_SINGLE = re.compile(rf"^\s*{_N}\s*(\+)?\s*{_UNIT}\s*(\+)?(.*)$", re.I)


def parse_exp_field(text: str | None, bare: str = "exact") -> tuple[float | None, float | None]:
    """Parse a structured experience field into (min, max) years.

    '3-5 Years' -> (3, 5); '8-10+' -> (8, 10); '5+' / '1 Years+' -> (5, None);
    '0-6months' -> (0, 0.5); '6 months to 1 year' -> (0.5, 1); 'Freshers' -> (0, 0).
    A bare number ('5') is (5, 5) when bare="exact", (5, None) when bare="min".
    Anything else ('Mid-Senior', text with extra numbers) -> (None, None).
    """
    t = (text or "").strip()
    if not t:
        return None, None
    if re.fullmatch(r"(?i)\s*freshers?\s*", t):
        return 0.0, 0.0

    def yrs(v: str, unit: str | None) -> float:
        x = float(v)
        return round(x / 12, 2) if unit and unit.lower().startswith("mo") else x

    def clean_tail(tail: str) -> bool:     # trailing words only, no further numbers
        return not re.search(r"\d", tail) and \
            re.fullmatch(r"(?i)[\s+.]*(?:of\s+)?(?:exp(?:erience)?\.?)?[\s+.]*", tail) is not None

    m = _EXP_RANGE.match(t)
    if m:
        lo_v, lo_u, hi_v, hi_u, _, tail = m.groups()
        if not clean_tail(tail):
            return None, None
        # "0-6months": the unit after the max applies to both; "6 months to 1 year": separate units
        lo, hi = yrs(lo_v, lo_u or hi_u), yrs(hi_v, hi_u)
        if lo > hi or hi > 40:
            return None, None
        return lo, hi
    m = _EXP_SINGLE.match(t)
    if m:
        v, plus1, unit, plus2, tail = m.groups()
        if not clean_tail(tail):
            return None, None
        val = yrs(v, unit)
        if val > 40:
            return None, None
        if plus1 or plus2:
            return val, None
        return (val, val) if bare == "exact" else (val, None)
    return None, None


# ---------------------------------------------------------------------------
# Keka (Cloud Analogy)
# ---------------------------------------------------------------------------
class Keka(_Configured):
    """cfg: subdomain, widget_id, optional portal (default "default").
    One request for all active jobs (+1 for the portal's display settings,
    which say whether salary ranges are shown publicly)."""
    _PERIOD_MULT = {4: 1, 3: 12}       # Keka salaryPeriod: 4 Annual, 3 Monthly (0 n/a, 1 hourly, 2 bi-weekly)

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        c = self.cfg
        base = f"https://{c['subdomain']}.keka.com/careers/"
        portal = c.get("portal", "default")
        jobs = http.get_json(f"{base}api/embedjobs/{portal}/active/{c['widget_id']}")
        if not isinstance(jobs, list):
            raise FetchError(f"{self.name}: expected a JSON list of jobs, got {type(jobs).__name__}")
        try:
            info = http.get_json(f"{base}api/organization/{portal}/careerportalinfo")
            fields = [str(f).lower() for f in ((info.get("jobListingSetting") or {}).get("jobFields") or [])]
            salary_shown = "salaryrange" in fields
        except (FetchError, ValueError, AttributeError):
            salary_shown = False         # can't confirm salary is public: don't use it
        out = []
        for j in jobs:
            locs = []
            for l in j.get("jobLocations") or []:
                parts = [l.get("city") or l.get("name"), l.get("state"),
                         l.get("countryName") or l.get("countryCode")]
                locs.append(", ".join(p for p in parts if p))
            locs = [l for l in locs if l]
            if _in_india(locs) is False:
                continue
            exp_min, exp_max = parse_exp_field(j.get("experience"), bare="exact")
            smin = smax = None
            sr = j.get("salaryRange") or {}
            mult = self._PERIOD_MULT.get(sr.get("salaryPeriod"))
            if salary_shown and j.get("salaryRangeFormat") and mult and sr.get("currency") == "INR" \
                    and (sr.get("minimum") or 0) > 0 and (sr.get("maximum") or 0) >= sr["minimum"]:
                smin, smax = float(sr["minimum"]) * mult, float(sr["maximum"]) * mult
            emp = {1: "Part Time", 2: "Full Time"}.get(j.get("jobType"))
            out.append(self._posting(
                source_job_id=str(j["id"]), title=(j.get("title") or "").strip(),
                url=f"{base}{'' if portal == 'default' else portal + '/'}jobdetails/{j['id']}",
                locations=locs, description=html_to_text(j.get("description")),
                posted_date=parse_iso_date(j.get("publishedOn")), posted_date_exact=True,
                exp_min=exp_min, exp_max=exp_max, salary_min_inr=smin, salary_max_inr=smax,
                employment_type=emp,
                extra={"experience_text": j.get("experience"), "job_number": j.get("jobNumber"),
                       "department": j.get("departmentName"), "skills": j.get("skillNames")}))
        return out


# ---------------------------------------------------------------------------
# Rippling ATS (Copado)
# ---------------------------------------------------------------------------
class Rippling(_Configured):
    """cfg: board. The v1 list returns every job (one row per location, same
    uuid); detail requests only for new India jobs."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        api = f"https://api.rippling.com/platform/api/ats/v1/board/{self.cfg['board']}/jobs"
        rows = http.get_json(api)
        if not isinstance(rows, list):
            raise FetchError(f"{self.name}: expected a JSON list (pagination added?): {str(rows)[:200]}")
        jobs: dict[str, dict] = {}
        for r in rows:
            j = jobs.setdefault(r["uuid"], {"name": r.get("name") or "", "url": r.get("url"), "locs": []})
            loc = (r.get("workLocation") or {}).get("label")
            if loc and loc not in j["locs"]:
                j["locs"].append(loc)
        out = []
        for uuid, j in jobs.items():
            if not _india(j["locs"]):
                continue
            prev = known.get(uuid)
            if prev:
                desc, locs, posted, exact, url = (prev["description"], prev["locations"], prev["posted_date"],
                                                  prev["posted_date_exact"], prev["url"])
                emp = None
            else:
                d = http.get_json(f"{api}/{uuid}")
                parts = d.get("description") or {}
                if isinstance(parts, dict):
                    desc = "\n\n".join(html_to_text(parts.get(k)) for k in ("role", "company") if parts.get(k))
                else:
                    desc = html_to_text(str(parts))
                locs = list(dict.fromkeys(j["locs"] + [l for l in d.get("workLocations") or [] if l]))
                posted, exact = parse_iso_date(d.get("createdOn")), True
                url = d.get("url") or j["url"]
                emp = (d.get("employmentType") or {}).get("id")
            out.append(self._posting(
                source_job_id=uuid, title=j["name"].strip(), url=url or "",
                locations=locs, description=desc, posted_date=posted, posted_date_exact=exact,
                employment_type=emp))
        return out


# ---------------------------------------------------------------------------
# CloudFulcrum (inline Salesforce-backed JSON on the careers page)
# ---------------------------------------------------------------------------
class CloudFulcrum(_Configured):
    """cfg: url (careers page). Everything is in `var jobs = [...]` on one page.
    No posting date is published (posted_date None -> first-seen)."""
    _VAR = re.compile(r"\bvar\s+jobs\s*=\s*")

    def _jobs_array(self, html: str) -> list[dict]:
        m = self._VAR.search(html)
        if not m:
            raise FetchError(f"{self.name}: 'var jobs = [...]' not found on careers page")
        try:   # raw_decode stops at the end of the JSON value, whatever follows it
            arr, _ = json.JSONDecoder(strict=False).raw_decode(html, m.end())
        except ValueError as e:
            raise FetchError(f"{self.name}: could not parse jobs array: {e}") from e
        if not isinstance(arr, list):
            raise FetchError(f"{self.name}: jobs variable is not a list")
        return arr

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://www.cloudfulcrum.com/careers/")
        html = _get_html(http, page)
        arr = self._jobs_array(html)
        links = {jid: slug for slug, jid in re.findall(r"/job-details/([^/\"'<>\s]+)/(\w+)/", html)}
        out = []
        for j in arr:
            if not isinstance(j, dict) or not j.get("Id") or j.get("Post__c") is False:
                continue
            jid, name = j["Id"], (j.get("Name") or "").strip()
            desc = html_to_text(j.get("Job_Description__c"))
            loc = (j.get("Location__c") or "").strip()
            if not loc:   # fall back to the description's "Location:" line
                m = re.search(r"(?im)^\s*location\s*[:\-–]\s*(.+)$", desc)
                loc = m.group(1).strip() if m else ""
            locs = [loc] if loc else []
            if _foreign(locs):
                continue
            exp_min, exp_max = parse_exp_field(str(j.get("Experience_in_years__c") or ""), bare="min")
            slug = links.get(jid) or _slug(name)
            out.append(self._posting(
                source_job_id=jid, title=name,
                url=f"https://www.cloudfulcrum.com/job-details/{slug}/{jid}/",
                locations=locs, description=desc, posted_date=None, posted_date_exact=False,
                exp_min=exp_min, exp_max=exp_max, employment_type=j.get("Type__c"),
                extra={"skills": j.get("Skills__c")}))
        return out


# ---------------------------------------------------------------------------
# Grazitti Interactive (server-rendered table; JSON-LD on detail pages)
# ---------------------------------------------------------------------------
class Grazitti(_Configured):
    """cfg: url (listing page). id = /job/{slug}/. Detail page only for new slugs."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://www.grazitti.com/company/careers/job-listing/")
        s = _soup(_get_html(http, page))
        table = s.select_one("table.job-openings-main-table")
        if table is None:
            raise FetchError(f"{self.name}: job table not found")
        out = []
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if not tds:
                continue   # header row
            a = tds[0].find("a", href=True)
            if a is None or len(tds) < 3:
                raise FetchError(f"{self.name}: unexpected row layout: {tr.get_text(' ', strip=True)[:120]}")
            url = urljoin(page, a["href"])
            m = re.search(r"/job/([^/]+)/?$", urlparse(url).path)
            if not m:
                raise FetchError(f"{self.name}: unexpected job link {url}")
            sid, title = m.group(1), a.get_text(" ", strip=True)
            exp_text, loc = tds[1].get_text(" ", strip=True), tds[2].get_text(" ", strip=True)
            locs = [loc] if loc else []
            if _in_india(locs) is False:
                continue
            exp_min, exp_max = parse_exp_field(exp_text, bare="exact")
            prev = known.get(sid)
            if prev:
                desc, posted, exact = prev["description"], prev["posted_date"], prev["posted_date_exact"]
            else:
                jp = _jobposting(_get_html(http, url))
                if jp is None:
                    raise FetchError(f"{self.name}: no JobPosting JSON-LD on {url}")
                desc = "\n\n".join(html_to_text(jp.get(k)) for k in
                                   ("description", "responsibilities", "skills", "qualifications")
                                   if jp.get(k))
                posted, exact = parse_iso_date(jp.get("datePosted")), bool(jp.get("datePosted"))
            out.append(self._posting(
                source_job_id=sid, title=title, url=url, locations=locs, description=desc,
                posted_date=posted, posted_date_exact=exact, exp_min=exp_min, exp_max=exp_max,
                extra={"experience_text": exp_text}))
        return out


# ---------------------------------------------------------------------------
# Cyntexa (WordPress job cards; JSON-LD on detail pages)
# ---------------------------------------------------------------------------
class Cyntexa(_Configured):
    """cfg: url. id = /careers/{slug}/. Some listings are evergreen (datePosted 2023):
    the real datePosted is kept."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://cyntexa.com/careers/")
        s = _soup(_get_html(http, page))
        cards = s.select("div.job")
        if not cards and not s.select_one("h3.job-title, .job-details, #jobs, .jobs"):
            raise FetchError(f"{self.name}: no job cards found (layout changed?)")
        out, seen = [], set()
        for card in cards:
            h = card.select_one("h3.job-title")
            a = (h.find("a", href=True) if h else None) or card.find("a", href=True)
            if h is None or a is None:
                raise FetchError(f"{self.name}: card without title/link")
            url = urljoin(page, a["href"])
            m = re.search(r"/careers/([^/]+)/?$", urlparse(url).path)
            if not m:
                raise FetchError(f"{self.name}: unexpected job link {url}")
            sid = m.group(1)
            if sid in seen:
                continue
            seen.add(sid)
            title = (h.get("data-title") or h.get_text(" ", strip=True)).strip()
            loc_el, exp_el, type_el = (card.select_one(".job-details .location"),
                                       card.select_one(".job-details .experience"),
                                       card.select_one(".job-details .flexible"))
            card_loc = loc_el.get_text(" ", strip=True) if loc_el else ""
            exp_text = exp_el.get_text(" ", strip=True) if exp_el else ""
            emp = type_el.get_text(" ", strip=True) if type_el else None
            if _in_india([card_loc]) is False:      # e.g. "USA"
                continue
            prev = known.get(sid)
            if prev:
                desc, locs, posted, exact = (prev["description"], prev["locations"],
                                             prev["posted_date"], prev["posted_date_exact"])
            else:
                page = _get_html(http, url)
                jp = _jobposting(page)
                if jp is None:
                    # A few pages lack the JSON-LD block. The job is still listed on the
                    # careers page, so keep it: take the page's main text, no posted date.
                    soup = BeautifulSoup(page, "html.parser")
                    main = soup.select_one(".entry-content, article, main") or soup.body
                    text = main.get_text("\n", strip=True) if main else ""
                    if len(text) < 200:
                        raise FetchError(f"{self.name}: job page without JSON-LD or content: {url}")
                    jp = {"description": text}
                desc = html_to_text(jp.get("description"))
                posted, exact = parse_iso_date(jp.get("datePosted")), bool(jp.get("datePosted"))
                locs = [card_loc] if card_loc else []
                jl = jp.get("jobLocation")
                for place in (jl if isinstance(jl, list) else [jl]):
                    addr = (place or {}).get("address") or {}
                    if isinstance(addr, dict):
                        ld_loc = ", ".join(str(addr[k]) for k in ("addressLocality", "addressRegion",
                                                                   "addressCountry") if addr.get(k))
                        # "Remote"/"Onsite" cards: the JSON-LD place says which country
                        if ld_loc and ld_loc not in locs and _in_india([card_loc]) is not True:
                            locs.append(ld_loc)
            if _in_india(locs) is False:
                continue
            out.append(self._posting(
                source_job_id=sid, title=title, url=url, locations=locs, description=desc,
                posted_date=posted, posted_date_exact=exact,
                exp_min=parse_exp_field(exp_text)[0], exp_max=parse_exp_field(exp_text)[1],
                employment_type=emp, extra={"experience_text": exp_text,
                                            "department": card.get("data-department")}))
        return out


# ---------------------------------------------------------------------------
# Ksolves (cards linking to careers-form?jobid=N)
# ---------------------------------------------------------------------------
class Ksolves(_Configured):
    """cfg: url. jobid values are small integers (1, 2, 3...) that look positional,
    so the id is "{jobid}-{title-slug}": if ids are ever renumbered a posting
    reappears as new instead of inheriting another job's stored description."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://www.ksolves.com/careers")
        s = _soup(_get_html(http, page))
        cards = s.select("div.jobcard")
        if not cards and not s.select_one(".job-card-col, .jobcards, [class*=jobcard]"):
            raise FetchError(f"{self.name}: no job cards found (layout changed?)")
        out = []
        for card in cards:
            h, a = card.select_one(".jobcard-title"), card.select_one("a[href*='jobid=']")
            if h is None or a is None:
                raise FetchError(f"{self.name}: card without title/jobid link")
            url = urljoin(page, a["href"])
            jobid = (parse_qs(urlparse(url).query).get("jobid") or [""])[0]
            title = h.get_text(" ", strip=True)
            if not jobid:
                raise FetchError(f"{self.name}: no jobid in {url}")
            sid = f"{jobid}-{_slug(title)}"
            tags = [t.get_text(" ", strip=True) for t in card.select(".jobcard-tag")]
            loc = tags[0] if tags else ""
            exp_text = tags[1] if len(tags) > 1 else ""
            locs = [l.strip() for l in re.split(r"[/,|]", loc) if l.strip()]
            if _in_india(locs) is False:
                continue
            prev = known.get(sid)
            if prev:
                desc = prev["description"]
            else:
                d = _soup(_get_html(http, url))
                body, h1 = d.select_one(".ks-career-body__left"), d.select_one("h1")
                if body is None:
                    raise FetchError(f"{self.name}: description block not found on {url}")
                if h1 and _slug(h1.get_text()) != _slug(title):
                    raise FetchError(f"{self.name}: detail page title {h1.get_text(strip=True)!r} "
                                     f"!= card title {title!r}")
                desc = html_to_text(str(body))
            exp_min, exp_max = parse_exp_field(exp_text)
            out.append(self._posting(
                source_job_id=sid, title=title, url=url, locations=locs, description=desc,
                posted_date=None, posted_date_exact=False, exp_min=exp_min, exp_max=exp_max,
                extra={"experience_text": exp_text, "jobid": jobid}))
        return out


# ---------------------------------------------------------------------------
# Girikon (WordPress "jobopenings" posts)
# ---------------------------------------------------------------------------
class Girikon(_Configured):
    """cfg: url. Titles carry the location and an id: 'Salesforce Developer –
    Noida, India (#Girik1075)'. id = Girik number. Detail page only for new ids
    whose title location isn't clearly foreign. The company intro paragraphs
    ("Girikon is a Salesforce Gold Partner ... Service Cloud, MuleSoft ...") are
    dropped from the description: they are on every posting and would make
    PeopleSoft/JDE roles look like Salesforce roles (too few postings for the
    pipeline's own boilerplate stripping to kick in)."""
    _INTRO = re.compile(r"(?i)^\s*girikon\s+is\s+(?!looking\b)")

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://www.girikon.com/career/")
        s = _soup(_get_html(http, page))
        links = s.select("a[href*='/jobopenings/']")
        if not links:   # no way to tell "zero openings" from a redesign: fail safe
            raise FetchError(f"{self.name}: no /jobopenings/ links on careers page")
        out, seen = [], set()
        for a in links:
            url = urljoin(page, a["href"])
            path = urlparse(url).path
            if not re.search(r"/jobopenings/[^/]+/?$", path):
                continue          # e.g. the /blog/jobopenings/ index link
            text = a.get_text(" ", strip=True)
            m = re.search(r"girik\s*(\d+)", text + " " + path, re.I)
            sid = f"Girik{m.group(1)}" if m else path.rstrip("/").rsplit("/", 1)[-1]
            if sid in seen:
                continue
            seen.add(sid)
            title_full = re.sub(r"\s*\(#?\s*girik\s*\d+\s*\)\s*$", "", text, flags=re.I).strip()
            parts = [p.strip() for p in re.split(r"\s+[–—-]\s+", title_full) if p.strip()]
            title_loc = parts[-1] if len(parts) > 1 else ""
            loc_india = _in_india([title_loc]) if title_loc else None
            if title_loc and _foreign([title_loc]):
                continue          # e.g. "Phoenix, AZ"
            if loc_india is True:
                title_full = " – ".join(parts[:-1])   # location lives in `locations`
            prev = known.get(sid)
            if prev:
                desc, locs, posted, exact = (prev["description"], prev["locations"],
                                             prev["posted_date"], prev["posted_date_exact"])
            else:
                html = _get_html(http, url)
                d = _soup(html)
                main = d.select_one("#main") or d.select_one("div.jobopenings-single")
                if main is None:
                    raise FetchError(f"{self.name}: job body not found on {url}")
                for para in main.find_all("p"):
                    if self._INTRO.match(para.get_text(" ", strip=True)):
                        para.decompose()
                desc = html_to_text(str(main))
                lm = re.search(r"(?im)^\s*location\s*[–—:-]+\s*:?\s*(.+)$", desc)
                locs = [l for l in [lm.group(1).strip() if lm else "", title_loc] if l]
                posted = None
                for it in _jsonld(html):
                    if it.get("@type") == "WebPage" and it.get("datePublished"):
                        posted = parse_iso_date(it["datePublished"])
                        break
                exact = posted is not None
            if _foreign(locs):
                continue
            out.append(self._posting(
                source_job_id=sid, title=title_full, url=url, locations=locs, description=desc,
                posted_date=posted, posted_date_exact=exact))
        return out


# ---------------------------------------------------------------------------
# Concretio (Squarespace text blocks; no ids, no detail pages)
# ---------------------------------------------------------------------------
class Concretio(_Configured):
    """cfg: url. Reads the "Open Positions" section (title + experience blocks
    and one shared "Location:" line). id = slug of the title. Uses only the
    HTML page (Squarespace ?format=json is disallowed by robots.txt)."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        page = self.cfg.get("url", "https://www.concret.io/careers")
        s = _soup(_get_html(http, page))
        blocks = s.select("div.sqs-html-content")
        start = next((i for i, b in enumerate(blocks)
                      if (b.find(["h1", "h2", "h3"]) and
                          b.find(["h1", "h2", "h3"]).get_text(strip=True).lower() == "open positions")), None)
        if start is None:
            raise FetchError(f"{self.name}: 'Open Positions' section not found")
        shared_loc, positions = "", []
        for b in blocks[start + 1:]:
            if b.find(["h1", "h2", "h3"]):
                break              # next section
            ps = [p.get_text(" ", strip=True) for p in b.find_all("p")]
            ps = [p for p in ps if p]
            if not ps:
                continue
            if len(ps) == 1 and ps[0].lower().startswith("location"):
                shared_loc = re.sub(r"(?i)^location\s*:?\s*", "", ps[0]).strip()
                continue
            positions.append((ps[0], ps[1:]))
        locs = [l.strip() for l in re.split(r"\s*(?:&|,|/|\band\b)\s*", shared_loc) if l.strip()]
        out = []
        for title, rest in positions:
            exp_text = rest[0] if rest else ""
            exp_min, exp_max = parse_exp_field(exp_text)
            desc = "\n".join(filter(None, [title, exp_text, *rest[1:],
                                           f"Location: {shared_loc}" if shared_loc else ""]))
            out.append(self._posting(
                source_job_id=_slug(title), title=title, url=page, locations=locs,
                description=desc, description_is_snippet=True, posted_date=None,
                posted_date_exact=False, exp_min=exp_min, exp_max=exp_max,
                extra={"experience_text": exp_text}))
        return out


# ---------------------------------------------------------------------------
# Jooble (aggregator; incomplete by nature - see module docstring)
# ---------------------------------------------------------------------------
JOOBLE_QUERIES = ["salesforce", "salesforce developer", "salesforce consultant", "mulesoft"]
JOOBLE_PAGE_SIZE = 100            # ResultOnPage; verified to be honoured
JOOBLE_MAX_PAGES_PER_QUERY = 12   # Jooble serves ~1,100 results per query, then empty pages


class Jooble(Source):
    name = "jooble"
    kind = "aggregator"
    india_scoped = True             # location=India; "work from home" rows have no country
    complete = False                # a relevance-ranked sample: exempt from the gone rule
    expire_after_days = 7           # user decision: count while seen in the last 7 days
    max_days_old = 30               # and only if updated in the last 30 days (as Adzuna)
    allow_incomplete = False        # set True by an orchestrator that honours `complete`

    def __init__(self, queries: list[str] | None = None, max_requests: int | None = None):
        self.queries = queries or JOOBLE_QUERIES
        self.max_requests = max_requests or int(os.environ.get("JOOBLE_MAX_REQUESTS", "50"))

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        if not self.allow_incomplete:
            raise FetchError("jooble: results are incomplete by design; the orchestrator must skip the "
                             "gone rule for complete=False sources and set allow_incomplete=True")
        key = os.environ.get("JOOBLE_API_KEY")
        if not key:
            raise FetchError("JOOBLE_API_KEY not set in .env")
        endpoint = os.environ.get("JOOBLE_ENDPOINT", "https://in.jooble.org/api/{key}")
        url = endpoint.replace("{key}", key) if "{key}" in endpoint else endpoint.rstrip("/") + "/" + key
        seen: dict[str, RawPosting] = {}
        used = 0
        self.stats = {}
        for q in self.queries:
            page, got, total = 1, 0, None
            while page <= JOOBLE_MAX_PAGES_PER_QUERY and used < self.max_requests:
                try:
                    data = http.post_json(url, {"keywords": q, "location": "India", "page": page,
                                                "ResultOnPage": JOOBLE_PAGE_SIZE})
                except FetchError as e:   # never echo the key-bearing URL
                    raise FetchError(f"jooble: request failed for {q!r} page {page}: "
                                     f"{str(e).replace(key, '***')}") from None
                used += 1
                if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                    raise FetchError(f"jooble: unexpected response shape for {q!r} page {page}")
                if total is None:
                    total = int(data.get("totalCount") or 0)
                jobs = data["jobs"]
                got += len(jobs)
                for j in jobs:
                    p = self._to_posting(j)
                    if p and p.source_job_id not in seen:
                        seen[p.source_job_id] = p
                if len(jobs) < JOOBLE_PAGE_SIZE or got >= total:
                    break         # end of what Jooble will serve for this query
                page += 1
            self.stats[q] = {"total_count": total, "served": got, "pages": page}
        self.stats["_requests"] = used
        cutoff = datetime.now(config.IST).date() - timedelta(days=self.max_days_old)
        return [p for p in seen.values() if p.posted_date and p.posted_date >= cutoff]

    def _to_posting(self, j: dict) -> RawPosting | None:
        jid = j.get("id")
        if jid in (None, ""):
            return None
        link = j.get("link") or ""
        stable = link.split("?", 1)[0] or link     # drop per-search tracking params
        loc = html_to_text(j.get("location"))
        return RawPosting(
            source=self.name, source_kind=self.kind, source_job_id=str(jid),
            title=html_to_text(j.get("title")), company=html_to_text(j.get("company")),
            url=stable, locations=[loc] if loc else [],
            description=html_to_text(j.get("snippet")).replace("\xa0", " ").strip(),
            description_is_snippet=True,
            posted_date=parse_iso_date(j.get("updated")), posted_date_exact=False,  # "updated", not posted
            employment_type=j.get("type") or None,
            extra={"salary_text": j.get("salary") or None, "via": j.get("source")})


PLATFORMS = {"keka": Keka, "rippling": Rippling, "cloudfulcrum": CloudFulcrum, "grazitti": Grazitti,
             "cyntexa": Cyntexa, "ksolves": Ksolves, "girikon": Girikon, "concretio": Concretio,
             "jooble": Jooble}
