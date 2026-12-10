"""Turn a source's RawPostings into stored rows (or audited rejections)."""
from __future__ import annotations

import json

from .classify import classify
from .models import RawPosting
from .normalize import (LAKH, MAX_PLAUSIBLE_LPA, MIN_PLAUSIBLE_LPA, display_company,
                        normalize_company, normalize_title, parse_experience,
                        parse_locations, parse_salary)
from .sources.base import Source


def _plausible_salary(lo, hi) -> bool:
    return lo is not None and hi is not None and \
        MIN_PLAUSIBLE_LPA * LAKH <= lo <= hi <= MAX_PLAUSIBLE_LPA * LAKH


BOILERPLATE_MIN_POSTINGS = 8
BOILERPLATE_SHARE = 0.5


def strip_boilerplate(raws: list[RawPosting], known: set[str] | None = None) -> set[str]:
    """Remove paragraphs repeated across most of a source's postings (company blurbs,
    EEO statements). Without this, a blurb like "Agentforce is the future of AI"
    would tag every Salesforce Inc. job with Agentforce. Mutates descriptions.

    `known` is the boilerplate already learned for this source (stored in the DB),
    because on later runs most postings come back already cleaned and a blurb in a
    few new postings would fall under the threshold. Returns the full set to store.
    """
    common = set(known or ())
    if len(raws) >= BOILERPLATE_MIN_POSTINGS:
        counts: dict[str, int] = {}
        for r in raws:
            for para in {x.strip() for x in (r.description or "").split("\n") if len(x.strip()) >= 40}:
                counts[para] = counts.get(para, 0) + 1
        common |= {p for p, n in counts.items() if n >= BOILERPLATE_SHARE * len(raws)}
    if common:
        for r in raws:
            r.description = "\n".join(x for x in (r.description or "").split("\n") if x.strip() not in common)
    return common


def process(source: Source, raws: list[RawPosting],
            boilerplate: set[str] | None = None) -> tuple[list[dict], list[dict], set[str]]:
    rows, rejected = [], []
    boilerplate = strip_boilerplate(raws, boilerplate)
    for r in raws:
        company = r.company or source.company or ""
        loc = parse_locations(r.locations)

        def reject(reason: str):
            rejected.append({"source": r.source, "source_job_id": r.source_job_id,
                             "company": company, "title": r.title,
                             "locations": json.dumps(r.locations), "url": r.url, "reason": reason})

        india_scoped = getattr(source, "india_scoped", False)
        if loc["in_india"] is not True and not (india_scoped and loc["in_india"] is None):
            reject("not-india")
            continue

        c = classify(r.title, r.description)
        if not c.is_salesforce:
            reject(c.match_reason)
            continue

        # Experience: structured value from the source wins; else parse title then text.
        if r.exp_min is not None:
            exp_min, exp_max, exp_method = r.exp_min, r.exp_max, "structured"
        else:
            exp_min, exp_max = parse_experience(r.title, r.description)
            exp_method = "parsed" if exp_min is not None else None

        # Salary: employer-stated only (predicted values were dropped by the adapter).
        if _plausible_salary(r.salary_min_inr, r.salary_max_inr or r.salary_min_inr):
            smin, smax, s_method = r.salary_min_inr, r.salary_max_inr or r.salary_min_inr, "structured"
        else:
            smin, smax = parse_salary(r.description)
            s_method = "parsed" if smin is not None else None

        rows.append({
            "id": f"{r.source}:{r.source_job_id}",
            "source": r.source, "source_kind": r.source_kind, "source_job_id": r.source_job_id,
            "company": display_company(company), "company_key": normalize_company(company),
            "title": r.title.strip(), "title_key": normalize_title(r.title),
            "url": r.url, "locations_raw": json.dumps(r.locations),
            "cities": json.dumps(loc["cities"]), "region": loc["region"],
            "is_remote": int(loc["is_remote"]), "is_hybrid": int(loc["is_hybrid"]),
            "description": r.description, "description_is_snippet": int(r.description_is_snippet),
            "posted_date": r.posted_date.isoformat() if r.posted_date else None,
            "posted_date_exact": int(r.posted_date_exact),
            "exp_min": exp_min, "exp_max": exp_max, "exp_method": exp_method,
            "salary_min_inr": smin, "salary_max_inr": smax, "salary_method": s_method,
            "employment_type": r.employment_type,
            "role": c.role, "seniority": c.seniority, "products": json.dumps(c.products),
            "is_mulesoft": int(c.is_mulesoft),
            "is_salesforce_inc": int(source.salesforce_inc or normalize_company(company) == "salesforce"),
            "match_reason": c.match_reason,
        })
    return rows, rejected, boilerplate
