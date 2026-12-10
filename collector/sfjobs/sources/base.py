"""Source adapter interface.

A source's fetch() must either return EVERY current posting in its scope or
raise. Partial results are never returned: a half-fetched source would make
the "gone" rule wrongly close jobs.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from html import unescape

from ..http import Http
from ..models import RawPosting
from .. import config


class Source:
    name: str = "base"
    kind: str = "company"          # "company" or "aggregator"
    company: str | None = None     # employer name for company career-site sources
    salesforce_inc: bool = False   # postings are by Salesforce Inc. itself
    # complete=False: the source can only be read as a sample (e.g. Jooble's ranked
    # results), so the 2-missed-runs gone rule can't apply. Its postings expire
    # EXPIRE_AFTER_DAYS after they were last seen instead.
    complete: bool = True
    expire_after_days: int | None = None

    def fetch(self, http: Http, known: dict[str, dict]) -> list[RawPosting]:
        """known: {source_job_id: {"title", "description", "locations", "posted_date",
        "posted_date_exact", "url"}} for postings already stored, so adapters can skip
        per-job detail requests without losing detail-only data."""
        raise NotImplementedError


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    t = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h\d)\s*/?>", "\n", html)
    t = re.sub(r"(?i)<\s*li[^>]*>", "\n• ", t)
    t = unescape(_TAG.sub(" ", unescape(t)))
    t = _WS.sub(" ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def today_ist() -> date:
    return datetime.now(config.IST).date()


_REL = re.compile(r"(\d+)\+?\s*(day|week|month|hour|minute)s?\s+ago", re.I)


def parse_relative_date(text: str | None, ref: date | None = None) -> tuple[date | None, bool]:
    """'Posted 3 Days Ago' / 'Posted Today' / 'Posted 30+ Days Ago' -> (date, exact?)."""
    if not text:
        return None, False
    ref = ref or today_ist()
    low = text.lower()
    if "today" in low or "just posted" in low or re.search(r"\b(hour|minute)s?\s+ago", low):
        return ref, False
    if "yesterday" in low:
        return ref - timedelta(days=1), False
    m = _REL.search(low)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        days = {"day": 1, "week": 7, "month": 30}.get(unit, 0) * n
        return ref - timedelta(days=days), False
    return None, False


def parse_iso_date(value) -> date | None:
    """Accepts ISO strings ('2026-12-01', '2026-12-01T10:00:00Z') or epoch millis."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        ts = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(ts, tz=config.IST).date()
    s = str(value).strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(config.IST).date()
    except ValueError:
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
