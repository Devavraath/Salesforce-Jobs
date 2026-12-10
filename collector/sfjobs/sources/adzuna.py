"""Adzuna India (https://developer.adzuna.com). Requires ADZUNA_APP_ID / ADZUNA_APP_KEY.

Terms: personal job search / personal research use; displayed ads must be
labelled "Adzuna" with a link (the dashboard does this). Only a description
snippet is returned. Predicted salaries (salary_is_predicted=1) are discarded:
the user chose employer-posted salaries only.
"""
from __future__ import annotations

import os

from ..http import FetchError, Http
from ..models import RawPosting
from .base import Source, html_to_text, parse_iso_date

# One OR-query covering the Salesforce vocabulary (Adzuna's what_or matches any word).
# The shared classifier then drops loose matches (e.g. sales roles that mention the CRM).
WHAT_OR = "salesforce sfdc mulesoft vlocity omnistudio pardot agentforce sfmc lwc"
# Only ads posted in the last 30 days count: Adzuna India keeps ads for years
# (2019 ads were seen still listed). User decision, 2026-12-11.
MAX_DAYS_OLD = 30
PAGE_SIZE = 50
MAX_PAGES = 120              # safety stop: 6,000 results


class Adzuna(Source):
    name = "adzuna"
    kind = "aggregator"

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
        if not app_id or not app_key:
            raise FetchError("ADZUNA_APP_ID / ADZUNA_APP_KEY not set in .env")
        seen: dict[str, RawPosting] = {}
        page, total = 1, None
        while True:
            data = http.get_json(
                f"https://api.adzuna.com/v1/api/jobs/in/search/{page}",
                params={"app_id": app_id, "app_key": app_key, "what_or": WHAT_OR,
                        "max_days_old": MAX_DAYS_OLD, "sort_by": "date",
                        "results_per_page": PAGE_SIZE, "content-type": "application/json"})
            if total is None:
                total = int(data.get("count") or 0)
            results = data.get("results") or []
            for j in results:
                seen.setdefault(str(j.get("id")), self._to_posting(j))
            if not results or page * PAGE_SIZE >= total:
                break
            page += 1
            if page > MAX_PAGES:
                raise FetchError(f"{total} results exceed {MAX_PAGES} pages; raise MAX_PAGES")
        # Paging a date-sorted list while new ads arrive can shift items between pages,
        # but every ad is still seen once; a big shortfall means pages were lost.
        if total and len(seen) < 0.97 * total:
            raise FetchError(f"incomplete: {len(seen)} unique of {total} reported")
        return list(seen.values())

    def _to_posting(self, j: dict) -> RawPosting:
        loc = j.get("location") or {}
        area = [a for a in (loc.get("area") or []) if a]
        # area runs country -> state -> district -> locality; the display name can list
        # a district next to the city ("Noida, Ghaziabad"), so use the most specific level.
        if len(area) >= 2:
            locations = [f"{area[-1]}, {area[1]}, India"]
        else:
            locations = [loc.get("display_name") or "India"]
        predicted = str(j.get("salary_is_predicted", "0")) == "1"
        smin = None if predicted else j.get("salary_min")
        smax = None if predicted else j.get("salary_max")
        return RawPosting(
            source=self.name, source_kind=self.kind, source_job_id=str(j.get("id")),
            title=html_to_text(j.get("title")),
            company=((j.get("company") or {}).get("display_name") or "").strip(),
            url=j.get("redirect_url") or "",
            locations=[l for l in locations if l],
            description=html_to_text(j.get("description")),
            description_is_snippet=True,
            posted_date=parse_iso_date(j.get("created")),
            posted_date_exact=True,
            salary_min_inr=float(smin) if smin else None,
            salary_max_inr=float(smax) if smax else None,
            employment_type=j.get("contract_time") or j.get("contract_type"),
            extra={"category": (j.get("category") or {}).get("label"),
                   "salary_was_predicted": predicted},
        )
