"""Adapters for career sites that only serve server-rendered HTML.

Configured per company in collector/companies/html_sites.json.

* successfactors_html - SAP SuccessFactors Career Site Builder ("jobs2web") sites.
  Uses only /search/ and /job/ pages; robots.txt disallows /services/,
  /applybutton/ and /talentcommunity/ on these sites.
* wipro_sitemap - careers.wipro.com: the public sitemap.xml lists every job URL,
  whose slug carries title + 3-letter country code. Wipro's search page and
  /services/ are not used. Only slugs (titles) are matched against the search
  terms: a Salesforce job with a generic title ("DEVELOPER") is missed.
* techmahindra - careers.techmahindra.com ASP.NET WebForms free-text search.
  Job details are session postbacks, so the card text (title, skills,
  experience, city) is all we get.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from html import unescape
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..http import FetchError, Http
from ..models import RawPosting
from .ats import _Configured, _india
from .base import html_to_text

DEFAULT_TERMS = ["salesforce", "mulesoft", "vlocity", "sfdc"]


def _terms(cfg: dict) -> list[str]:
    return list(dict.fromkeys(cfg.get("search_terms") or DEFAULT_TERMS))


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


# ---------------------------------------------------------------------------
# SAP SuccessFactors Career Site Builder
# ---------------------------------------------------------------------------
_SF_LABEL = re.compile(r"([\d,]+)\s*[–—-]\s*([\d,]+)\s+of\s+([\d,]+)")
_SF_JOB_ID = re.compile(r"/job/[^?#]*/(\d+)/?$")
_SF_META_DATE = re.compile(r"^\w{3}\s+(\w{3})\s+(\d{1,2})\s+[\d:]+\s+\S+\s+(\d{4})$")


def _int(s: str) -> int:
    return int(s.replace(",", ""))


def _sf_country(loc: str) -> str | None:
    """'Bengaluru, KA, IN, 560001' -> 'IN'; 'Plano, TX, US' -> 'US'; None if no code."""
    codes = [t.strip() for t in loc.split(",") if re.fullmatch(r"[A-Z]{2}", t.strip())]
    return codes[-1] if codes else None


def _sf_display_loc(loc: str) -> str:
    """'Bengaluru, KA, IN, 560001 +10 more…' -> 'Bengaluru, KA, India'.
    Only called for locations known to be in India; keeps them India-detectable."""
    loc = re.sub(r"\s*\+\s*\d+\s+more.*$", "", loc)
    toks = [t.strip() for t in loc.split(",") if t.strip() and not t.strip().isdigit()]
    if toks and toks[-1] == "IN":
        toks[-1] = "India"
    elif "India" not in toks:
        toks.append("India")
    return ", ".join(toks)


def _sf_row_date(s: str) -> date | None:
    s = s.strip()
    for fmt in ("%b %d, %Y", "%d %b %Y", "%m/%d/%y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _sf_meta_date(s: str | None) -> date | None:
    """'Wed Dec 09 00:00:00 UTC 2026' -> date(2026, 12, 9) (calendar date as published)."""
    m = _SF_META_DATE.match((s or "").strip())
    if not m:
        return None
    try:
        return datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    except ValueError:
        return None


def _descriptions(soup: BeautifulSoup) -> str:
    parts = [html_to_text(el.decode_contents()) for el in soup.select('[itemprop="description"]')
             if el.name != "meta"]
    return "\n\n".join(p for p in parts if p)


def _detail_title(soup: BeautifulSoup) -> str:
    el = next((e for e in soup.select('[itemprop="title"]') if e.name != "meta"), None) \
        or soup.select_one("h1#job-title")
    return _text(el)


class SuccessFactorsHtml(_Configured):
    """cfg: base (https://host), optional extra_params (dict added to the search query,
    e.g. {"optionsFacetsDD_country": "IN"}), optional location_search (default "India"),
    search_terms."""
    MAX_RESULTS = 1500   # per term; more means the India filter stopped working

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        base = self.cfg["base"].rstrip("/")
        rows: dict[str, dict] = {}
        for term in _terms(self.cfg):
            self._search(http, base, term, rows)

        out = []
        for jid, row in rows.items():
            if row["country"] not in (None, "IN"):
                continue                               # non-India row despite locationsearch
            if row["country"] is None and row["loc"] and not _india([row["loc"]]):
                continue
            prev = known.get(jid)
            if prev:   # seen before: reuse detail-page data instead of re-requesting it
                desc, locs = prev["description"], prev["locations"]
                posted, exact, url = prev["posted_date"], prev["posted_date_exact"], prev["url"]
                title = prev.get("title") or row["title"]
            else:
                d = self._detail(http, row["url"])
                # Detail page lists every location (the row shows one, "+N more").
                if d["locs"]:
                    india = [l for l, cc in d["locs"] if cc == "IN" or (cc is None and _india([l]))]
                elif row["loc"]:
                    india = [row["loc"]] if row["country"] == "IN" or _india([row["loc"]]) else []
                else:
                    india = []
                if not india:
                    continue
                desc, url = d["description"], d["url"] or row["url"]
                locs = list(dict.fromkeys(_sf_display_loc(l) for l in india))
                posted = d["posted"] or row["date"]
                exact = posted is not None
                # Full detail-page title; list titles are cut at ~100 chars on some sites.
                title = d["title"] or row["title"]
            out.append(self._posting(
                source_job_id=jid, title=title, url=url, locations=locs,
                description=desc, posted_date=posted, posted_date_exact=exact))
        return out

    def _search(self, http: Http, base: str, term: str, rows: dict[str, dict]) -> None:
        params = {"q": term, "locationsearch": self.cfg.get("location_search", "India"),
                  **(self.cfg.get("extra_params") or {}), "locale": "en_US"}
        startrow, total, seen = 0, None, set()
        while True:
            resp = http.request("GET", f"{base}/search/",
                                params={**params, **({"startrow": startrow} if startrow else {})})
            soup = _soup(resp.text)
            trs = soup.select("tr.data-row")
            label = soup.select_one(".paginationLabel")
            if not trs:
                attention = _text(soup.select_one("#attention"))
                if startrow == 0 and label is None and "no open positions" in attention.lower():
                    return                                     # genuinely zero results
                raise FetchError(f"{self.name}: no result rows for {term!r} at startrow={startrow} "
                                 f"({resp.url}); page layout changed?")
            m = _SF_LABEL.search(_text(label))
            if not m:
                raise FetchError(f"{self.name}: result count not found for {term!r} ({resp.url})")
            first, last, tot = (_int(g) for g in m.groups())
            if total is None:
                total = tot
                if total > self.MAX_RESULTS:
                    raise FetchError(f"{self.name}: {total} results for {term!r}; India filter ignored?")
            elif tot != total:
                raise FetchError(f"{self.name}: total changed {total}->{tot} while paging {term!r}")
            if first != startrow + 1 or last - first + 1 != len(trs):
                raise FetchError(f"{self.name}: page {first}-{last} has {len(trs)} rows "
                                 f"(expected startrow {startrow}) for {term!r}")
            for tr in trs:
                row = self._row(base, tr)
                seen.add(row["id"])
                rows.setdefault(row["id"], row)
            if last >= total:
                break
            startrow = last
        if len(seen) != total:
            raise FetchError(f"{self.name}: {term!r}: {len(seen)} unique jobs of {total} reported "
                             "(listing shifted while paging?)")

    def _row(self, base: str, tr) -> dict:
        a = tr.select_one("a.jobTitle-link")
        href = a.get("href") if a else None
        path = urlsplit(urljoin(base + "/", href)).path if href else ""
        m = _SF_JOB_ID.search(path)
        title = _text(a)
        if not m or not title:
            raise FetchError(f"{self.name}: unparseable result row: {_text(tr)[:120]!r}")
        loc_el = tr.select_one(".colLocation .jobLocation") or tr.select_one(".jobLocation")
        date_el = tr.select_one(".colDate .jobDate") or tr.select_one(".jobDate")
        loc = _text(loc_el)
        return {"id": m.group(1), "title": title, "url": urljoin(base + "/", href),
                "loc": loc, "country": _sf_country(loc) if loc else None,
                "date": _sf_row_date(_text(date_el)) if date_el else None}

    def _detail(self, http: Http, url: str) -> dict:
        resp = http.request("GET", url)
        soup = _soup(resp.text)
        desc = _descriptions(soup)
        if not desc:
            raise FetchError(f"{self.name}: no description on {url} (final {resp.url})")

        def meta(prop, root=soup):
            el = root.select_one(f'meta[itemprop="{prop}"]')
            return (el.get("content") or "").strip() if el else ""

        locs = []   # [(location text, country code or None)]
        for addr in soup.select('[itemprop="address"]'):
            cc = meta("addressCountry", addr)
            loc = ", ".join(filter(None, [meta("addressLocality", addr), meta("addressRegion", addr),
                                          cc])) or meta("streetAddress", addr)
            if loc:
                locs.append((loc, cc or _sf_country(loc)))
        canon = soup.select_one('link[rel="canonical"]')
        return {"description": desc, "title": _detail_title(soup),
                "posted": _sf_meta_date(meta("datePosted")),
                "locs": locs, "url": canon.get("href") if canon else None}


# ---------------------------------------------------------------------------
# Wipro (sitemap.xml + SuccessFactors job pages)
# ---------------------------------------------------------------------------
_WIPRO_INDIA = re.compile(r"-IND(?:-\d{6})?$")       # slug ends in country code + optional PIN
_WIPRO_CANON = re.compile(r"/job/([^/]+)/(\d+)-[a-z]{2}_[A-Z]{2}/?$")


def _unslug(slug: str) -> str:
    return re.sub(r"\s+", " ", unquote(unescape(slug)).replace("-", " ")).strip()


class WiproSitemap(_Configured):
    """cfg: base (default https://careers.wipro.com), search_terms (matched against
    the URL slug, i.e. the title only), min_sitemap_urls (sanity floor, default 1000)."""

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        base = self.cfg.get("base", "https://careers.wipro.com").rstrip("/")
        xml = http.request("GET", f"{base}/sitemap.xml").text
        entries = re.findall(r"<url>\s*<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]*)</lastmod>)?", xml)
        if "</urlset>" not in xml or len(entries) < self.cfg.get("min_sitemap_urls", 1000):
            raise FetchError(f"{self.name}: sitemap incomplete ({len(entries)} urls)")
        job_re = re.compile(rf"^{re.escape(base)}/job/([^/]+)/(\d+)/?$")
        terms = [t.lower() for t in _terms(self.cfg) if t]
        picked: dict[str, tuple[str, str, str]] = {}
        for loc, lastmod in entries:
            loc = unescape(loc.strip())
            m = job_re.match(loc)
            if not m:
                continue
            slug, jid = m.groups()
            words = unquote(slug)
            mi = _WIPRO_INDIA.search(words)
            if not mi:
                continue
            text = words[:mi.start()].replace("-", " ").lower()
            if terms and not any(t in text for t in terms):
                continue
            picked.setdefault(jid, (loc, slug, lastmod))

        out = []
        for jid, (loc, slug, lastmod) in picked.items():
            prev = known.get(jid)
            if prev:
                desc, locs, url = prev["description"], prev["locations"], prev["url"]
                posted, exact = prev["posted_date"], prev["posted_date_exact"]
                title = prev.get("title")
            else:
                d = self._detail(http, loc)
                desc, url, title = d["description"], d["url"], d["title"]
                locs = [", ".join(filter(None, [d["city"], d["state"], "India"]))]
                posted, exact = d["posted"], True
                if posted is None:   # sitemap lastmod is a page-update date, not a posting date
                    posted, exact = _parse_ymd(lastmod), False
            cm = _WIPRO_CANON.search(urlsplit(url or "").path)
            if not title:   # fallback: canonical URL slug, else sitemap slug (lossy)
                title = _unslug(cm.group(1)) if cm else _unslug(_WIPRO_INDIA.sub("", unquote(slug)))
            out.append(self._posting(
                source_job_id=jid, title=title, url=url or loc, locations=locs,
                description=desc, posted_date=posted, posted_date_exact=exact,
                extra={"requisition_id": cm.group(2)} if cm else {}))
        return out

    def _detail(self, http: Http, url: str) -> dict:
        resp = http.request("GET", url)      # 302 -> /job/{title}/{req}-en_US/
        soup = _soup(resp.text)
        desc = _descriptions(soup)
        if not desc:
            raise FetchError(f"{self.name}: no description on {url} (final {resp.url})")
        fields: dict[str, str] = {}
        for tok in soup.select(".joblayouttoken"):
            lab = tok.select_one(".joblayouttoken-label")
            if not lab:
                continue
            key = _text(lab).rstrip(":").strip().lower()
            val = _text(tok)[len(_text(lab)):].strip()
            fields.setdefault(key, val)
        posted = None
        if fields.get("posting start date"):
            try:
                posted = datetime.strptime(fields["posting start date"], "%m/%d/%y").date()
            except ValueError:
                posted = None
        canon = soup.select_one('link[rel="canonical"]')
        return {"description": desc, "title": _detail_title(soup), "city": fields.get("city"),
                "state": fields.get("state/province"), "posted": posted,
                "url": (canon.get("href") if canon else None) or resp.url}


def _parse_ymd(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "").strip()[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Tech Mahindra (ASP.NET WebForms)
# ---------------------------------------------------------------------------
_TM_URL = "https://careers.techmahindra.com/CurrentOpportunity.aspx"
_TM_STATE = ["__VIEWSTATE", "__VIEWSTATEGENERATOR", "__VIEWSTATEENCRYPTED", "__EVENTVALIDATION"]
_TM_EXP = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*Y", re.I)


class TechMahindra(_Configured):
    """cfg: url (default CurrentOpportunity.aspx), search_terms.
    The free-text search matches title/skills worldwide; only India cities are kept."""
    MAX_ROWS = 300   # unfiltered list is ~480; more than this means the search was ignored

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        url = self.cfg.get("url", _TM_URL)
        page = http.request("GET", url).text
        found: dict[str, dict] = {}
        for term in _terms(self.cfg):
            soup = _soup(page)
            state = {}
            for n in _TM_STATE:
                el = soup.find("input", attrs={"name": n})
                if el is None and n != "__VIEWSTATEENCRYPTED":
                    raise FetchError(f"{self.name}: form field {n} missing; page layout changed?")
                if el is not None:
                    state[n] = el.get("value", "")
            resp = http.request("POST", url, data={
                "__EVENTTARGET": "", "__EVENTARGUMENT": "", "__LASTFOCUS": "", **state,
                "ctl00$ContentPlaceHolder1$txtAdvanceSearch": term,
                "ctl00$ContentPlaceHolder1$btnFreeSearch": "Search"})
            if urlsplit(resp.url).path.lower() != urlsplit(url).path.lower():
                raise FetchError(f"{self.name}: search for {term!r} redirected to {resp.url}")
            page = resp.text
            for it in self._parse(page, term):
                found.setdefault(it["code"], it)

        out = []
        for code, it in found.items():
            city = it["location"].strip()
            if not city or not _india([city]):
                continue                       # TM lists worldwide jobs by city name only
            city = city.title()
            # The card's skill field is the job's primary skill (cut at ~15 chars by the site);
            # the classifier reads a leading "Primary skills:" line as a required skill.
            desc = "\n".join(filter(None, [
                f"Primary skills: {it['skills']}" if it["skills"] else "", it["title"],
                f"Experience: {it['experience']}" if it["experience"] else "",
                f"Location: {city}"]))
            m = _TM_EXP.search(it["experience"] or "")
            exp_min, exp_max = (float(m.group(1)), float(m.group(2))) if m else (None, None)
            out.append(self._posting(
                source_job_id=code, title=it["title"], url=self.cfg.get("url", _TM_URL),
                locations=[f"{city}, India"], description=desc, description_is_snippet=True,
                posted_date=None, posted_date_exact=False, exp_min=exp_min, exp_max=exp_max,
                extra={"category": it["category"]} if it["category"] else {}))
        return out

    def _parse(self, page: str, term: str) -> list[dict]:
        soup = _soup(page)
        if soup.find("input", attrs={"name": "ctl00$ContentPlaceHolder1$txtAdvanceSearch"}) is None:
            raise FetchError(f"{self.name}: search form missing in response for {term!r}")
        codes = soup.select('input[name$="$HdnJobCode"]')
        if not codes:
            if "no jobs available" in _text(soup.select_one(".lbl-no-jobs")).lower():
                return []
            raise FetchError(f"{self.name}: no rows and no 'No jobs available' for {term!r}")
        if len(codes) > self.MAX_ROWS:
            raise FetchError(f"{self.name}: {len(codes)} rows for {term!r}; search ignored?")
        if soup.select('a[id*="rptPager"]'):
            # Seen only on the unfiltered landing list; search results were unpaged in recon.
            raise FetchError(f"{self.name}: search results for {term!r} are paged (not supported)")
        items = []
        for inp in codes:
            box = inp.parent
            code = (inp.get("value") or "").strip()
            cat = box.find("span")
            title_el = box.find("div")
            p = box.find("p")
            fields = {}
            for b in p.find_all("b") if p else []:
                val = []
                for sib in b.next_siblings:
                    if getattr(sib, "name", None) in ("br", "b"):
                        break
                    val.append(sib.get_text(" ") if hasattr(sib, "get_text") else str(sib))
                key = _text(b).rstrip(":").strip().lower()
                fields[key] = re.sub(r"\s+", " ", " ".join(val)).strip().lstrip(":").strip()
            title = _text(title_el)
            if not code or not title or "location" not in fields:
                raise FetchError(f"{self.name}: unparseable job card for {term!r}: {_text(box)[:120]!r}")
            items.append({"code": code, "title": title, "category": _text(cat),
                          "skills": fields.get("skill set", ""),
                          "experience": fields.get("experience", ""),
                          "location": fields.get("location", "")})
        return items


PLATFORMS = {"successfactors_html": SuccessFactorsHtml, "wipro_sitemap": WiproSitemap,
             "techmahindra": TechMahindra}
