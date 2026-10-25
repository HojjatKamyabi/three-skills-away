"""Shared test helpers: a fake HTTP client that answers from saved fixtures, and a test config."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
import requests
import yaml

from jobmarket.config import Config, load_config

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).parent.parent
DETAIL_REF = "10001-1003688345-S"  # the only BA ad with a saved detail fixture


def fixture_json(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeHttp:
    """Stands in for jobmarket.http.Http: no network, answers from tests/fixtures."""

    def __init__(self, fail: set[str] | None = None):
        self.calls: list[str] = []
        self.fail = fail or set()  # URL parts that should raise, to test error handling

    def get_json(self, url, params=None, headers=None):
        self.calls.append(url)
        if any(part in url for part in self.fail):
            raise requests.ConnectionError(f"simulated failure for {url}")
        if "pc/v6/jobs" in url:
            return fixture_json("arbeitsagentur_search.json")
        if "jobdetails" in url:
            if url.endswith(base64.b64encode(DETAIL_REF.encode()).decode()):
                return fixture_json("arbeitsagentur_detail.json")
            raise requests.HTTPError("404 Client Error: Not Found")
        if "arbeitnow.com" in url:
            return fixture_json("arbeitnow.json")
        if "greenhouse.io/v1/boards/celonis" in url:
            return fixture_json("greenhouse_celonis.json")
        if "ashbyhq.com/posting-api/job-board/langdock" in url:
            return fixture_json("ashby_langdock.json")
        raise requests.HTTPError(f"404 Client Error: Not Found for url: {url}")

    def get_text(self, url, params=None, headers=None):
        self.calls.append(url)
        if "personio.jobs.personio.de" in url:
            return (FIXTURES / "personio_personio.xml").read_text(encoding="utf-8")
        raise requests.HTTPError(f"404 Client Error: Not Found for url: {url}")


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """The real config/config.yaml, with storage moved to a temporary folder."""
    companies = tmp_path / "companies.yaml"
    companies.write_text(
        yaml.safe_dump(
            {
                "companies": [
                    {"name": "Celonis", "ats": "greenhouse", "slug": "celonis"},
                    {"name": "Closed Board", "ats": "greenhouse", "slug": "gone"},
                    {"name": "Langdock", "ats": "ashby", "slug": "langdock"},
                    {"name": "Personio", "ats": "personio", "slug": "personio"},
                ]
            }
        ),
        encoding="utf-8",
    )
    base = load_config(REPO / "config" / "config.yaml")
    return base.model_copy(
        update={
            "companies_file": companies,
            "request_delay_s": 0,
            "storage": base.storage.model_copy(
                update={"raw_dir": tmp_path / "raw", "database": tmp_path / "jobs.duckdb"}
            ),
        }
    )
