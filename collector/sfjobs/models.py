"""The normalized job posting every source produces."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class RawPosting:
    """What a source adapter returns, before classification/normalization."""

    source: str                 # e.g. "adzuna", "workday:salesforce"
    source_kind: str            # "company" (career site) or "aggregator"
    source_job_id: str          # stable id within the source
    title: str
    company: str
    url: str
    locations: list[str] = field(default_factory=list)   # raw location strings
    description: str = ""       # full text or snippet (see description_is_snippet)
    description_is_snippet: bool = False
    posted_date: date | None = None
    posted_date_exact: bool = True   # False if derived from "Posted 3 days ago" etc.
    # Structured values when the source provides them:
    exp_min: float | None = None
    exp_max: float | None = None
    salary_min_inr: float | None = None   # annual INR
    salary_max_inr: float | None = None
    employment_type: str | None = None
    extra: dict = field(default_factory=dict)
