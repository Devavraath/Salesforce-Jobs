"""Adapters for hiring platforms with public job-board endpoints.

Each adapter is configured per company in collector/companies.json.
Greenhouse, Lever, SmartRecruiters, Ashby and Workable publish these APIs for
job boards. Workday's /wday/cxs endpoint is undocumented (user accepted this).
"""
from __future__ import annotations

from ..http import FetchError, Http
from ..models import RawPosting
from ..normalize import parse_locations
from .base import Source, html_to_text, parse_iso_date, parse_relative_date


def _india(locations: list[str]) -> bool:
    return parse_locations(locations)["in_india"] is True


class _Configured(Source):
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.company = cfg["company"]
        self.salesforce_inc = bool(cfg.get("salesforce_inc"))
        self.name = f"{cfg['platform']}:{cfg['key']}"
        self.kind = "company"

    def _posting(self, **kw) -> RawPosting:
        return RawPosting(source=self.name, source_kind=self.kind, company=self.company, **kw)


# ---------------------------------------------------------------------------
class Workday(_Configured):
    """cfg: host (e.g. salesforce.wd12.myworkdayjobs.com), tenant, site,
    facets (appliedFacets dict restricting to India), search_terms (list; "" = all)."""
    PAGE = 20

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        c = self.cfg
        base = f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}"
        public = f"https://{c['host']}/en-US/{c['site']}"
        found: dict[str, dict] = {}
        for term in c.get("search_terms", [""]):
            offset, total = 0, None
            while True:
                data = http.post_json(f"{base}/jobs", {
                    "appliedFacets": c.get("facets", {}), "limit": self.PAGE,
                    "offset": offset, "searchText": term})
                if total is None:                # Workday reports total on the first page only
                    total = int(data.get("total") or 0)
                items = data.get("jobPostings") or []
                for it in items:
                    path = it.get("externalPath")
                    if path:
                        found.setdefault(path, it)
                offset += self.PAGE
                if not items or offset >= total:
                    break
                if offset > 5000:
                    raise FetchError(f"{self.name}: >5000 results for {term!r}; check facets")
        out = []
        for path, it in found.items():
            req_id = (it.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0]
            prev = known.get(req_id)
            if prev:   # seen before: reuse detail-page data instead of re-requesting it
                desc, locations = prev["description"], prev["locations"]
                posted, exact, url, emp = prev["posted_date"], prev["posted_date_exact"], prev["url"], None
            else:
                detail = (http.get_json(f"{base}{path}") or {}).get("jobPostingInfo") or {}
                desc = html_to_text(detail.get("jobDescription"))
                locations = [detail.get("location") or it.get("locationsText") or ""] + \
                    list(detail.get("additionalLocations") or [])
                if detail.get("startDate"):
                    posted, exact = parse_iso_date(detail.get("startDate")), True
                else:
                    posted, exact = parse_relative_date(it.get("postedOn"))
                url, emp = detail.get("externalUrl") or f"{public}{path}", detail.get("timeType")
            if not c.get("facets") and not _india(locations):
                continue
            out.append(self._posting(
                source_job_id=req_id, title=it.get("title") or "", url=url,
                locations=[l for l in locations if l], description=desc,
                posted_date=posted, posted_date_exact=exact, employment_type=emp))
        return out


# ---------------------------------------------------------------------------
class Greenhouse(_Configured):
    """cfg: board (board token)."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        data = http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{self.cfg['board']}/jobs",
                             params={"content": "true"})
        out = []
        for j in data.get("jobs", []):
            locs = [(j.get("location") or {}).get("name") or ""] + \
                   [o.get("location") or o.get("name") or "" for o in j.get("offices") or []]
            if not _india(locs):
                continue
            out.append(self._posting(
                source_job_id=str(j["id"]), title=j.get("title", ""), url=j.get("absolute_url", ""),
                locations=[l for l in locs if l], description=html_to_text(j.get("content")),
                posted_date=parse_iso_date(j.get("first_published") or j.get("updated_at")),
                posted_date_exact=bool(j.get("first_published"))))
        return out


class Lever(_Configured):
    """cfg: site (lever account), optional eu: true."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        host = "api.eu.lever.co" if self.cfg.get("eu") else "api.lever.co"
        out, skip = [], 0
        while True:
            page = http.get_json(f"https://{host}/v0/postings/{self.cfg['site']}",
                                 params={"mode": "json", "skip": skip, "limit": 100})
            for j in page:
                cats = j.get("categories") or {}
                locs = list(cats.get("allLocations") or []) or [cats.get("location") or ""]
                if not _india(locs):
                    continue
                lists = "\n".join(f"{l.get('text','')}\n{html_to_text(l.get('content'))}"
                                  for l in j.get("lists") or [])
                desc = "\n".join(filter(None, [j.get("descriptionPlain"), lists, j.get("additionalPlain")]))
                out.append(self._posting(
                    source_job_id=j["id"], title=j.get("text", ""), url=j.get("hostedUrl", ""),
                    locations=[l for l in locs if l], description=desc,
                    posted_date=parse_iso_date(j.get("createdAt")),
                    employment_type=cats.get("commitment")))
            if len(page) < 100:
                break
            skip += 100
        return out


class SmartRecruiters(_Configured):
    """cfg: company_id."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        cid, out, offset = self.cfg["company_id"], [], 0
        while True:
            data = http.get_json(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings",
                                 params={"country": "in", "limit": 100, "offset": offset})
            content = data.get("content") or []
            for j in content:
                loc = j.get("location") or {}
                locs = [", ".join(filter(None, [loc.get("city"), loc.get("region"), loc.get("country")]))]
                if loc.get("remote"):
                    locs.append("Remote")
                desc = (known.get(j["id"]) or {}).get("description")
                if desc is None:
                    d = http.get_json(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings/{j['id']}")
                    secs = ((d.get("jobAd") or {}).get("sections") or {})
                    desc = "\n".join(html_to_text((secs.get(k) or {}).get("text"))
                                     for k in ("jobDescription", "qualifications", "additionalInformation"))
                out.append(self._posting(
                    source_job_id=j["id"], title=j.get("name", ""),
                    url=f"https://jobs.smartrecruiters.com/{cid}/{j['id']}",
                    locations=locs, description=desc, posted_date=parse_iso_date(j.get("releasedDate")),
                    employment_type=(j.get("typeOfEmployment") or {}).get("label")))
            offset += len(content)
            if not content or offset >= int(data.get("totalFound") or 0):
                break
        return out


class Ashby(_Configured):
    """cfg: board (job board name)."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        data = http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{self.cfg['board']}",
                             params={"includeCompensation": "true"})
        out = []
        for j in data.get("jobs", []):
            locs = [j.get("location") or ""] + [
                (s.get("location") if isinstance(s, dict) else str(s)) or ""
                for s in j.get("secondaryLocations") or []]
            if not _india(locs):
                continue
            out.append(self._posting(
                source_job_id=j["id"], title=j.get("title", ""), url=j.get("jobUrl", ""),
                locations=[l for l in locs if l] + (["Remote"] if j.get("isRemote") else []),
                description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                posted_date=parse_iso_date(j.get("publishedAt")),
                employment_type=j.get("employmentType")))
        return out


class Workable(_Configured):
    """cfg: account."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        data = http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{self.cfg['account']}",
                             params={"details": "true"})
        out = []
        for j in data.get("jobs", []):
            locs = [", ".join(filter(None, [l.get("city"), l.get("region"), l.get("country")]))
                    for l in j.get("locations") or []] or \
                   [", ".join(filter(None, [j.get("city"), j.get("state"), j.get("country")]))]
            if j.get("telecommuting"):
                locs.append("Remote")
            if not _india(locs):
                continue
            out.append(self._posting(
                source_job_id=j.get("shortcode") or j.get("id"), title=j.get("title", ""),
                url=j.get("url") or j.get("shortlink") or "", locations=locs,
                description=html_to_text(j.get("description")),
                posted_date=parse_iso_date(j.get("published_on") or j.get("created_at")),
                employment_type=j.get("employment_type")))
        return out


PLATFORMS = {"workday": Workday, "greenhouse": Greenhouse, "lever": Lever,
             "smartrecruiters": SmartRecruiters, "ashby": Ashby, "workable": Workable}
