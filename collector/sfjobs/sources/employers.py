"""Adapters for large employers' own career-site search APIs.

These are the JSON endpoints each careers page itself calls (undocumented,
public, no login). Configured per company in collector/companies/employers.json.
Every adapter searches with cfg "search_terms" (default: _DEFAULT_TERMS),
de-duplicates by requisition id, and raises FetchError rather than returning
a partial result. Salesforce-relevance filtering is left to the classifier.

Only the fields listed in each adapter are copied out of a response: some
responses carry personal data (e.g. Zwayam's candidateEmails/recruiter
fields, Oracle's ExternalContactEmail) which must never be stored.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import date, datetime
from urllib.parse import quote

from ..http import FetchError, Http
from ..models import RawPosting
from .ats import _Configured, _india
from .base import html_to_text, parse_iso_date, parse_relative_date, today_ist

_DEFAULT_TERMS = ["salesforce", "mulesoft", "vlocity", "sfdc"]


def _terms(cfg: dict) -> list[str]:
    return list(cfg.get("search_terms") or _DEFAULT_TERMS)


def _json(resp, name: str):
    try:
        return resp.json()
    except ValueError as e:
        raise FetchError(f"{name}: non-JSON response from {resp.url}: {resp.text[:200]!r}") from e


def _check_total(name: str, term: str, got: int, total: int) -> None:
    if got < total:
        raise FetchError(f"{name}: {term!r} reported {total} jobs but only {got} unique were returned")


def _num(v) -> float | None:
    """'5yrs' -> 5.0, '6.0' -> 6.0, 11 -> 11.0, None/'' -> None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:\.\d+)?", str(v))
    return float(m.group()) if m else None


_EXP_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)", re.I)


def _exp_range(text: str | None) -> tuple[float | None, float | None]:
    """Structured 'Experience: 5-10 years' / '5 - 8 Years' field -> (5, 10)."""
    m = _EXP_RANGE.search(text or "")
    if not m:
        return None, None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if lo <= hi else (None, None)


def _with_india(cities: list[str]) -> list[str]:
    """Bare city names from an India-filtered endpoint -> 'City, India'."""
    out = []
    for c in cities:
        c = (c or "").strip()
        if c and c not in out:
            out.append(c if re.search(r"\bindia\b", c, re.I) else f"{c}, India")
    return out


# ---------------------------------------------------------------------------
class Accenture(_Configured):
    """accenture.com careers search (Elastic vector search, India country filter).

    cfg: country_site (default in-en), search_terms.
    An empty keyword returns all ~10k India jobs (capped), so terms are required.
    One request per term: maxResultSize 500 is accepted and avoids page drift.
    """
    india_scoped = True
    URL = "https://www.accenture.com/api/accenture/elastic/findjobs"
    PAGE = 500

    def _page(self, http: Http, term: str, start: int) -> dict:
        site = self.cfg.get("country_site", "in-en")
        form = {"startIndex": str(start), "maxResultSize": str(self.PAGE), "jobKeyword": term,
                "jobCountry": "India", "jobLanguage": "en", "countrySite": site, "sortBy": "1",
                "searchType": "vectorSearch", "enableQueryBoost": "true", "minScore": "0.7",
                "getFeedbackJudgmentEnabled": "true", "useCleanEmbedding": "true", "score": "true",
                "totalHits": "true", "debugQuery": "false", "jobFilters": "[]"}
        r = http.request("POST", self.URL, files={k: (None, v) for k, v in form.items()},
                         headers={"CSRF-Token": ""})
        d = _json(r, self.name)
        if not isinstance(d, dict) or not isinstance(d.get("data"), list):
            raise FetchError(f"{self.name}: unexpected response for {term!r}: {str(d)[:200]}")
        return d

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        site = self.cfg.get("country_site", "in-en")
        found: dict[str, dict] = {}
        for term in _terms(self.cfg):
            start, total, ids = 0, None, set()
            while True:
                d = self._page(http, term, start)
                hits = d.get("totalHits") or {}
                if total is None:
                    total = int(hits.get("total") or 0)
                    if str(hits.get("overMaxHits")).lower() == "true":
                        raise FetchError(f"{self.name}: {term!r} exceeds the API's max hits")
                items = d["data"]
                for j in items:
                    rid = j.get("requisitionId")
                    if not rid:
                        raise FetchError(f"{self.name}: row without requisitionId")
                    ids.add(rid)
                    found.setdefault(rid, j)
                start += len(items)
                if not items or start >= total:
                    break
            _check_total(self.name, term, len(ids), total)

        out = []
        for rid, j in found.items():
            if (j.get("country") or "").strip().lower() != "india":
                continue
            locs = _with_india(j.get("location") or []) or ["India"]
            if (j.get("remoteType") or "").strip():
                locs.append(j["remoteType"].strip())
            posted, exact = _accenture_date(j.get("postedDateText"))
            exp_min, exp_max = _exp_range(j.get("yearsOfExperience"))
            desc = html_to_text(j.get("jobDescription")) or j.get("jobDescriptionClean") or ""
            url = (j.get("jobDetailUrl") or "").replace("{0}", site)
            out.append(self._posting(
                source_job_id=rid, title=j.get("title") or "", url=url, locations=locs,
                description=desc, posted_date=posted, posted_date_exact=exact,
                exp_min=exp_min, exp_max=exp_max,
                employment_type=j.get("employeeType") or j.get("jobScheduleDescription")))
        return out


def _accenture_date(text: str | None) -> tuple[date | None, bool]:
    low = (text or "").lower()
    if "24 hours" in low:            # "Posted within last 24 hours"
        return today_ist(), False
    return parse_relative_date(text)   # "Posted 2 days ago", "more than 1 month ago" (-> 30d)


# ---------------------------------------------------------------------------
class IBM(_Configured):
    """IBM careers search (www-api.ibm.com search API, filtered to India).

    Descriptions are the search snippet only: the job detail page is behind
    bot protection, so it is not requested.
    """
    india_scoped = True
    URL = "https://www-api.ibm.com/search/api/v2"
    PAGE = 100

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        found: dict[str, dict] = {}
        for term in _terms(self.cfg):
            offset, total, ids = 0, None, set()
            while True:
                body = {
                    "appId": "careers", "scopes": ["careers2"],
                    "query": {"bool": {
                        "must": [{"simple_query_string": {"query": term, "fields": [
                            "keywords^1", "body^1", "url^2", "description^2", "h1s_content^2",
                            "title^3", "field_text_01"]}}],
                        "filter": [{"term": {"field_keyword_05": "India"}}]}},
                    "size": self.PAGE, "from": offset,
                    "sort": [{"_score": "desc"}, {"pageviews": "desc"}],
                    "lang": "zz", "localeSelector": {}, "sm": {"query": term, "lang": "zz"},
                    "_source": ["_id", "title", "url", "description", "field_keyword_17",
                                "field_keyword_08", "field_keyword_18", "field_keyword_19",
                                "field_keyword_05", "dcdate", "field_text_01"]}
                d = http.post_json(self.URL, body, headers={"Origin": "https://www.ibm.com"})
                hits = (d or {}).get("hits")
                if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list):
                    raise FetchError(f"{self.name}: unexpected response for {term!r}: {str(d)[:200]}")
                if total is None:
                    total = int((hits.get("total") or {}).get("value") or 0)
                    if (hits.get("total") or {}).get("relation") not in (None, "eq"):
                        raise FetchError(f"{self.name}: {term!r} total is not exact")
                items = hits["hits"]
                for h in items:
                    s = h.get("_source") or {}
                    jid = s.get("field_text_01")
                    if jid in (None, ""):
                        raise FetchError(f"{self.name}: row without job id")
                    jid = str(jid)
                    ids.add(jid)
                    found.setdefault(jid, s)
                offset += len(items)
                if not items or offset >= total:
                    break
            _check_total(self.name, term, len(ids), total)

        out = []
        for jid, s in found.items():
            if (s.get("field_keyword_05") or "").strip().lower() != "india":
                continue
            city = re.sub(r",\s*IN$", "", (s.get("field_keyword_19") or "").strip())
            locs = _with_india([city]) or ["India"]
            if (s.get("field_keyword_17") or "").strip().lower() in ("hybrid", "remote"):
                locs.append(s["field_keyword_17"].strip())
            out.append(self._posting(
                source_job_id=jid, title=s.get("title") or "",
                url=s.get("url") or f"https://careers.ibm.com/careers/JobDetail?jobId={jid}",
                locations=locs, description=s.get("description") or "",
                description_is_snippet=True,
                posted_date=parse_iso_date(s.get("dcdate")), posted_date_exact=True))
        return out


# ---------------------------------------------------------------------------
class Capgemini(_Configured):
    """Capgemini jobstream API (country_code=en-in).

    cfg: country_code (default en-in), path (public site prefix, default in-en).
    updated_at is the last-update time, so dates are marked approximate.
    """
    india_scoped = True
    URL = "https://cg-jobstream-api.azurewebsites.net/api/job-search"
    PAGE = 50

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        cc = self.cfg.get("country_code", "en-in")
        path = self.cfg.get("path", "in-en")
        found: dict[str, dict] = {}
        for term in _terms(self.cfg):
            page, total, ids = 1, None, set()
            while True:
                d = _json(http.request("GET", self.URL, params={
                    "page": page, "size": self.PAGE, "search": term, "country_code": cc}), self.name)
                if not isinstance(d, dict) or not isinstance(d.get("data"), list):
                    raise FetchError(f"{self.name}: unexpected response for {term!r}: {str(d)[:200]}")
                if total is None:
                    total = int(d.get("total") or d.get("count") or 0)
                items = d["data"]
                for j in items:
                    jid = j.get("id")
                    if not jid:
                        raise FetchError(f"{self.name}: row without id")
                    ids.add(jid)
                    found.setdefault(jid, j)
                if not items or len(ids) >= total or page > 100:
                    break
                page += 1
            _check_total(self.name, term, len(ids), total)

        out = []
        for jid, j in found.items():
            if (j.get("country_code") or "").lower() != cc.lower():
                continue
            locs = _with_india((j.get("location") or "").split(",")) or ["India"]
            ref, src = j.get("ref"), (j.get("source") or "").lower()
            url = (f"https://www.capgemini.com/{path}/jobs/{ref}+{src}/" if ref and src
                   else j.get("apply_job_url") or "")
            out.append(self._posting(
                source_job_id=jid, title=j.get("title") or "", url=url, locations=locs,
                description=html_to_text(j.get("description")) or j.get("description_stripped") or "",
                posted_date=parse_iso_date(j.get("updated_at")), posted_date_exact=False,
                employment_type=j.get("contract_type") or None))
        return out


# ---------------------------------------------------------------------------
class OracleCE(_Configured):
    """Oracle Recruiting Cloud candidate-experience REST API.

    cfg: host, site (siteNumber), job_url (optional, with {id}; default is the
    Oracle-hosted candidate page), search_terms.
    No location filter is sent; rows are kept when a location's country is IN.
    One detail request per new India job (skipped for known ids).
    """
    PAGE = 25

    def _base(self) -> str:
        return f"https://{self.cfg['host']}/hcmRestApi/resources/latest"

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        c, site = self.cfg, self.cfg["site"]
        found: dict[str, dict] = {}
        for term in _terms(c):
            offset, total, ids = 0, None, set()
            while True:
                kw = quote(f'"{term}"', safe="")
                url = (f"{self._base()}/recruitingCEJobRequisitions?onlyData=true"
                       f"&expand=requisitionList.secondaryLocations"
                       f"&finder=findReqs;siteNumber={site},limit={self.PAGE},offset={offset},"
                       f"keyword={kw},sortBy=POSTING_DATES_DESC")
                d = _json(http.request("GET", url), self.name)
                items_wrap = (d or {}).get("items") or []
                if len(items_wrap) != 1:
                    raise FetchError(f"{self.name}: unexpected response for {term!r}: {str(d)[:200]}")
                w = items_wrap[0]
                if total is None:
                    total = int(w.get("TotalJobsCount") or 0)
                reqs = w.get("requisitionList") or []
                for r in reqs:
                    rid = r.get("Id")
                    if not rid:
                        raise FetchError(f"{self.name}: row without Id")
                    ids.add(str(rid))
                    found.setdefault(str(rid), r)
                offset += len(reqs)
                if not reqs or offset >= total:
                    break
                if offset > 2000:
                    raise FetchError(f"{self.name}: >2000 results for {term!r}")
            _check_total(self.name, term, len(ids), total)

        out = []
        for rid, r in found.items():
            sec = r.get("secondaryLocations") or []
            countries = [r.get("PrimaryLocationCountry")] + [s.get("CountryCode") for s in sec]
            if "IN" not in countries:
                continue
            locs = [r.get("PrimaryLocation") or ""] + [s.get("Name") or "" for s in sec]
            locs = [l for l in locs if l]
            prev = known.get(rid)
            if prev:
                desc, emp = prev["description"], None
            else:
                dd = _json(http.request(
                    "GET", f"{self._base()}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                           f"&finder=ById;Id=%22{rid}%22,siteNumber={site}"), self.name)
                det = ((dd or {}).get("items") or [None])[0]
                if not det:
                    raise FetchError(f"{self.name}: no detail for {rid}")
                desc = "\n\n".join(filter(None, (html_to_text(det.get(k)) for k in (
                    "ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"))))
                emp = det.get("JobSchedule")
            tmpl = c.get("job_url") or f"https://{c['host']}/hcmUI/CandidateExperience/en/sites/{site}/job/{{id}}"
            out.append(self._posting(
                source_job_id=rid, title=r.get("Title") or "", url=tmpl.format(id=rid),
                locations=locs, description=desc, posted_date=parse_iso_date(r.get("PostedDate")),
                posted_date_exact=True, employment_type=emp))
        return out


# ---------------------------------------------------------------------------
class RippleHire(_Configured):
    """RippleHire candidate career site.

    cfg: host, token, geo (the site's India geo value, e.g. "India" / "IND").
    The search is geo-filtered to India. One detail request per new job.
    """
    india_scoped = True
    PAGE = 50

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        c = self.cfg
        cand = f"https://{c['host']}/candidate/?token={c['token']}&source=CAREERSITE"
        http.request("GET", cand)        # sets the session cookie
        hdrs = {"Accept": "application/json, text/plain, */*",
                "X-Requested-With": "XMLHttpRequest", "Referer": cand}
        found: dict[str, dict] = {}
        for term in _terms(c):
            page, total, ids = 0, None, set()
            while True:
                params = {"page": page, "search": term, "token": c["token"], "source": "CAREERSITE",
                          "pagesize": self.PAGE, "geo": c["geo"]}
                d = _json(http.request("POST", f"https://{c['host']}/candidate/candidatejobsearch",
                                       data={"careerSiteUrlParams": json.dumps(params), "lang": "en"},
                                       headers=hdrs), self.name)
                if not isinstance(d, dict) or d.get("errorStatus") != "success":
                    raise FetchError(f"{self.name}: search failed for {term!r}: {str(d)[:200]}")
                if total is None:
                    total = int(d.get("totalJobCount") or 0)
                items = d.get("jobVoList") or []
                for j in items:
                    seq = j.get("jobSeq")
                    if not seq:
                        raise FetchError(f"{self.name}: row without jobSeq")
                    ids.add(str(seq))
                    found.setdefault(str(seq), j)
                if not items or len(ids) >= total or page > 50:
                    break
                page += 1
            _check_total(self.name, term, len(ids), total)

        out = []
        for seq, j in found.items():
            locs = _with_india(re.split(r"[,/]", j.get("locations") or "")) or ["India"]
            exp_min, exp_max = _exp_range(j.get("jobReqExp"))
            url = f"{cand}#detail/job/{seq}"
            prev = known.get(seq)
            if prev:
                desc, posted, exact, emp = prev["description"], prev["posted_date"], prev["posted_date_exact"], None
            else:
                dd = _json(http.request("GET", f"https://{c['host']}/candidate/candidatejobdetail", params={
                    "token": c["token"], "jobSeq": seq, "source": "CAREERSITE", "lang": "en"},
                    headers=hdrs), self.name)
                vo = (dd or {}).get("jobVO")
                if not isinstance(vo, dict):
                    raise FetchError(f"{self.name}: no detail for jobSeq {seq}")
                desc = html_to_text(vo.get("jobDesc"))
                posted, exact = _ripple_date(vo)
                emp = vo.get("jobTypeCustom3")
            out.append(self._posting(
                source_job_id=seq, title=(j.get("jobTitle") or "").strip(), url=url, locations=locs,
                description=desc, posted_date=posted, posted_date_exact=exact,
                exp_min=exp_min, exp_max=exp_max, employment_type=emp,
                extra={"job_code": j.get("jobCode")}))
        return out


def _ripple_date(vo: dict) -> tuple[date | None, bool]:
    try:
        return datetime.strptime(vo.get("jobPostingDate") or "", "%d-%b-%Y").date(), True
    except ValueError:
        d = parse_iso_date(((vo.get("publishDetails") or {}).get("CAREER_SITE")))
        return d, d is not None


# ---------------------------------------------------------------------------
class Zwayam(_Configured):
    """Zwayam-hosted career sites (public.zwayam.com search).

    cfg: domain, company_id (base64 id the site sends), job_url_base (public
    job page prefix; the job's slug is appended), search_terms.
    Not location-filtered; rows are kept when a job location's country is India.
    One detail request per new India job (skipped for known ids).
    Responses include candidate/recruiter emails: only the fields below are read.
    """
    URL = "https://public.zwayam.com/jobs/search"
    DETAIL_URL = "https://public.zwayam.com/jobs-service/v1/jobs/careersite"

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        c = self.cfg
        found: dict[str, dict] = {}
        for term in _terms(c):
            start, total, ids = 0, None, set()
            while True:
                crit = {"paginationStartNo": start, "selectedCall": "sort",
                        "sortCriteria": {"name": "modifiedDate", "isAscending": False},
                        "anyOfTheseWords": term}
                form = {"filterCri": json.dumps(crit), "domain": c["domain"], "companyId": c["company_id"]}
                d = _json(http.request("POST", self.URL, files={k: (None, v) for k, v in form.items()}),
                          self.name)
                data = (d or {}).get("data")
                if (d or {}).get("code") != 200 or not isinstance(data, dict) \
                        or not isinstance(data.get("data"), list):
                    raise FetchError(f"{self.name}: unexpected response for {term!r}: {str(d)[:200]}")
                if total is None:
                    total = int(data.get("totalCount") or 0)
                items = data["data"]
                for h in items:
                    s = h.get("_source") or {}
                    jid = s.get("id") or h.get("_id")
                    if not jid:
                        raise FetchError(f"{self.name}: row without id")
                    ids.add(str(jid))
                    found.setdefault(str(jid), _zwayam_fields(s))
                start += len(items)
                if not items or start >= total:
                    break
                if start > 2000:
                    raise FetchError(f"{self.name}: >2000 results for {term!r}")
            _check_total(self.name, term, len(ids), total)

        out = []
        for jid, s in found.items():
            locs, india = [], False
            for rec in s["loc_records"]:
                country = (rec.get("country") or "").strip()
                india = india or country.lower() == "india"
                txt = rec.get("formattedLocation") or ", ".join(filter(None, [rec.get("city"), country]))
                if txt and txt not in locs:
                    locs.append(txt)
            if not s["loc_records"] and (s.get("text1") or "").strip().lower() == "india":
                india = True       # Persistent stores the country in text1
                locs = _with_india(re.split(r"\s*/\s*", s.get("loc_text") or "")) or ["India"]
            if not india:
                continue
            if not _india(locs):
                locs = _with_india(locs) or ["India"]
            lo, hi = _num(s.get("min_exp")), _num(s.get("max_exp"))
            if hi is None or lo is None or hi <= 0 or lo > hi:
                lo = hi = None
            slug = s.get("slug") or ""
            prev = known.get(jid)
            if prev:
                desc = prev["description"]
            elif slug:
                desc = self._detail(http, slug, jid) or html_to_text(s.get("desc_html")) or s.get("desc_text") or ""
            else:
                raise FetchError(f"{self.name}: job {jid} has no jobUrl slug for its detail request")
            out.append(self._posting(
                source_job_id=jid, title=(s.get("title") or "").strip(),
                url=f"{c['job_url_base']}{slug}" if slug else f"https://{c['domain']}/",
                locations=locs, description=desc,
                posted_date=parse_iso_date(s.get("created")), posted_date_exact=True,
                exp_min=lo, exp_max=hi, extra={"ref": s.get("ref")}))
        return out

    def _detail(self, http: Http, slug: str, jid: str) -> str:
        """Full description + structured skills (search results only carry a short teaser)."""
        cid = base64.b64decode(self.cfg["company_id"]).decode()
        d = http.post_json(self.DETAIL_URL, {"jobUrl": slug, "externalSource": "CAREERSITE",
                                             "campusUrl": "empty", "companyId": cid})
        if not isinstance(d, dict) or str(d.get("id")) != jid:
            raise FetchError(f"{self.name}: detail for {jid} returned {str(d)[:200]}")
        parts = [html_to_text(d.get("longDescription"))]
        if (d.get("skillSet") or "").strip():
            parts.append(f"Skills required: {d['skillSet'].strip()}")
        if (d.get("desiredSkill") or "").strip():
            parts.append(f"Desirable skills: {d['desiredSkill'].strip()}")
        return "\n\n".join(p for p in parts if p)


def _zwayam_fields(s: dict) -> dict:
    """Copy only non-personal fields out of a Zwayam job document."""
    return {
        "title": s.get("jobTitle"), "slug": s.get("jobUrl"), "text1": s.get("text1"),
        "loc_text": s.get("locationSeparatedbySlash"),
        "loc_records": [{"city": r.get("city"), "country": r.get("country"),
                         "formattedLocation": r.get("formattedLocation")}
                        for r in (s.get("jobLocationRecord") or []) if isinstance(r, dict)],
        "created": s.get("createdDate"), "ref": s.get("referenceNumber") or s.get("refNumber"),
        "min_exp": s.get("minYearOfExperience"), "max_exp": s.get("maxYrsOfExperience"),
        "desc_html": s.get("mediumDescription"), "desc_text": s.get("mediumDescriptionWithoutHtml"),
    }


PLATFORMS = {"accenture": Accenture, "ibm": IBM, "capgemini": Capgemini,
             "oracle_ce": OracleCE, "ripplehire": RippleHire, "zwayam": Zwayam}
