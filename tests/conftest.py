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


def not_found() -> requests.Response:
    response = requests.Response()
    response.status_code = 404
    return response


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
        if "api.eu.lever.co/v0/postings/example" in url:
            return fixture_json("lever_example.json")
        if "lever.co" in url:  # Lever's other site, or a company that is on neither
            raise requests.HTTPError("404 Client Error", response=not_found())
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
                    {"name": "Example", "ats": "lever", "slug": "example"},
                    {"name": "Personio", "ats": "personio", "slug": "personio"},
                ]
            }
        ),
        encoding="utf-8",
    )
    base = load_config(REPO / "config" / "config.yaml")
    llm = base.llm.model_copy(
        update={
            "delay_s": 0,
            "prompt_file": REPO / "prompts" / "extract.md",
            "skills_file": REPO / "config" / "skills.yaml",
            "cache_dir": tmp_path / "llm_cache",
        }
    )
    # Every source is on here, also a paused one: its parser is still tested on fixtures.
    sources = base.sources.model_copy(
        update={
            "arbeitsagentur": base.sources.arbeitsagentur.model_copy(update={"enabled": True}),
            "arbeitnow": base.sources.arbeitnow.model_copy(update={"page_delay_s": 0}),
        }
    )
    return base.model_copy(
        update={
            "sources": sources,
            "companies_file": companies,
            "request_delay_s": 0,
            "storage": base.storage.model_copy(
                update={"raw_dir": tmp_path / "raw", "database": tmp_path / "jobs.duckdb"}
            ),
            "llm": llm,
        }
    )
