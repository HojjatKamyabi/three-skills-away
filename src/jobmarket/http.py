"""One polite HTTP client for all sources: a pause between requests, retries with backoff."""

from __future__ import annotations

import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from jobmarket import __version__

USER_AGENT = (
    f"jobmarket/{__version__} (research project; "
    "+https://github.com/HojjatKamyabi/three-skills-away)"
)


class Http:
    """GET requests with a minimum delay between calls and automatic retries.

    Retries cover rate limits (429) and server errors (5xx), waiting 2, 4, 8 s in between and
    honouring a ``Retry-After`` header. Sources receive this object, so tests can pass a fake.
    """

    def __init__(self, delay_s: float = 1.0, timeout_s: float = 30.0, retries: int = 3):
        self.delay_s = delay_s
        self.timeout_s = timeout_s
        self._last_request = 0.0
        retry = Retry(
            total=retries,
            backoff_factor=2,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
            raise_on_status=False,  # return the last answer, so callers can see its status
        )
        self.session = requests.Session()
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.headers["User-Agent"] = USER_AGENT

    def get(self, url: str, params: dict | None = None, headers: dict | None = None):
        wait = self.delay_s - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            return self.session.get(url, params=params, headers=headers, timeout=self.timeout_s)
        finally:
            self._last_request = time.monotonic()

    def get_json(self, url: str, params: dict | None = None, headers: dict | None = None) -> Any:
        response = self.get(url, params=params, headers=headers)
        response.raise_for_status()
        return response.json()

    def get_text(self, url: str, params: dict | None = None, headers: dict | None = None) -> str:
        response = self.get(url, params=params, headers=headers)
        response.raise_for_status()
        if "charset" not in response.headers.get("Content-Type", "").lower():
            response.encoding = "utf-8"  # requests would assume Latin-1 and break umlauts
        return response.text
