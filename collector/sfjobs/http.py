"""Polite HTTP client: fixed UA, delay between requests, bounded retries."""
from __future__ import annotations

import logging
import os
import time

import requests

from . import config

log = logging.getLogger(__name__)


SECRET_ENV_VARS = ("JOOBLE_API_KEY", "ADZUNA_APP_KEY", "ADZUNA_APP_ID")


def redact(text: object) -> str:
    """Replace API keys (which some APIs put in the URL) with *** in logs and errors."""
    out = str(text)
    for var in SECRET_ENV_VARS:
        val = os.environ.get(var)
        if val and len(val) >= 6:
            out = out.replace(val, "***")
    return out


class FetchError(RuntimeError):
    """A source could not be fetched completely. The whole source run fails."""

    def __init__(self, msg: object):
        super().__init__(redact(msg))


class Http:
    def __init__(self, delay: float = config.REQUEST_DELAY_SECONDS, retries: int = 3):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": config.USER_AGENT,
                               "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
                               "Accept-Language": "en-IN,en;q=0.9"})
        self.delay = delay
        self.retries = retries
        self._last = 0.0
        self.requests_made = 0

    def _wait(self) -> None:
        gap = time.monotonic() - self._last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last = time.monotonic()

    def request(self, method: str, url: str, **kw) -> requests.Response:
        kw.setdefault("timeout", config.REQUEST_TIMEOUT_SECONDS)
        last_exc: Exception | None = None
        for attempt in range(1, self.retries + 1):
            self._wait()
            try:
                self.requests_made += 1
                r = self.s.request(method, url, **kw)
                if r.status_code == 429 and "jooble" in url:
                    # Jooble's 429 means the daily quota is spent; retrying can't help.
                    raise FetchError(f"HTTP 429 (daily quota used up) from {url}")
                if r.status_code in (429, 500, 502, 503, 504):
                    raise FetchError(f"HTTP {r.status_code} from {url}")
                if r.status_code >= 400:
                    # 4xx (other than 429) won't fix itself on retry
                    raise FetchError(f"HTTP {r.status_code} from {url}: {r.text[:200]!r}")
                return r
            except (requests.RequestException, FetchError) as e:
                last_exc = e
                if isinstance(e, FetchError) and "HTTP 4" in str(e) and (
                        "429" not in str(e) or "daily quota" in str(e)):
                    break
                backoff = 2 ** attempt
                log.warning("attempt %d/%d failed for %s: %s; retrying in %ss",
                            attempt, self.retries, redact(url), redact(e), backoff)
                time.sleep(backoff)
        raise FetchError(str(last_exc))

    def get_json(self, url: str, **kw):
        return self.request("GET", url, **kw).json()

    def post_json(self, url: str, body: dict, **kw):
        headers = {"Content-Type": "application/json", **kw.pop("headers", {})}
        return self.request("POST", url, json=body, headers=headers, **kw).json()
