"""Jooble adapter against a canned response (no network, no quota)."""
from datetime import datetime, timedelta

from sfjobs import config
from sfjobs.sources.partners import Jooble


class FakeHttp:
    def __init__(self, pages):
        self.pages, self.calls = pages, 0

    def post_json(self, url, body, **kw):
        self.calls += 1
        return self.pages[min(body["page"], len(self.pages)) - 1]


def test_jooble_window_and_no_salary(monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "test-key")
    today = datetime.now(config.IST).date()
    fresh, stale = (today - timedelta(days=3)).isoformat(), (today - timedelta(days=45)).isoformat()
    page = {"totalCount": 2, "jobs": [
        {"id": 1, "title": "Salesforce Developer", "company": "Infosys", "location": "Pune",
         "snippet": "Apex, LWC", "salary": "Rs 1.5 - 3.5 lakhs p.a.", "link": "https://in.jooble.org/desc/1?x=y",
         "updated": fresh + "T00:00:00.0000000"},
        {"id": 2, "title": "Salesforce Admin", "company": "TCS", "location": "Chennai",
         "snippet": "Admin", "salary": "", "link": "https://in.jooble.org/desc/2", "updated": stale + "T00:00:00"},
    ]}
    src = Jooble(queries=["salesforce"])
    src.allow_incomplete = True
    out = src.fetch(FakeHttp([page]), {})
    assert [p.source_job_id for p in out] == ["1"]          # 45-day-old row dropped (30-day window)
    assert out[0].salary_min_inr is None                     # Jooble salaries never used
    assert out[0].url == "https://in.jooble.org/desc/1"      # tracking params stripped
    assert src.complete is False and src.expire_after_days == 7


def test_jooble_refuses_without_orchestrator_support(monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "test-key")
    import pytest
    from sfjobs.http import FetchError
    with pytest.raises(FetchError):
        Jooble(queries=["salesforce"]).fetch(FakeHttp([{"totalCount": 0, "jobs": []}]), {})


def test_keys_redacted(monkeypatch):
    from sfjobs.http import FetchError, redact
    monkeypatch.setenv("JOOBLE_API_KEY", "abcdef-123456")
    assert "abcdef" not in redact("https://in.jooble.org/api/abcdef-123456")
    assert "abcdef" not in str(FetchError("HTTP 429 from https://in.jooble.org/api/abcdef-123456"))
