"""Live checks against the real sources: skipped normally, run weekly by the canary workflow.

Run by hand with: uv run pytest -m live
They make a handful of requests and only check that each source still answers in the format
our parsers expect, so a change on their side shows up as a failing check, not as silent gaps.
"""

import pytest

from jobmarket.config import Company
from jobmarket.http import Http
from jobmarket.sources import SOURCES

pytestmark = pytest.mark.live


@pytest.fixture
def live_config(config):
    search = config.search.model_copy(update={"max_age_days": 30})
    return config.model_copy(update={"search": search, "request_delay_s": 1.0})


def first_jobs(name, config, n=3):
    records = []
    for record in SOURCES[name](Http(delay_s=1.0), config).collect():
        records.append(record)
        if len(records) == n:
            break
    return records


# The Arbeitsagentur is paused (decision 0004), so it gets no live requests either.
@pytest.mark.parametrize("name", ["arbeitnow"])
def test_search_sources_answer_and_parse(name, live_config):
    records = first_jobs(name, live_config)
    assert records, f"{name} returned no matching jobs"
    for record in records:
        assert SOURCES[name].parse(record).title


@pytest.mark.parametrize(
    ("ats", "slug"),
    [
        ("greenhouse", "celonis"),
        ("ashby", "langdock"),
        ("lever", "finn"),
        ("lever", "unzer"),  # on Lever's EU site
        ("personio", "personio"),
    ],
)
def test_company_boards_answer_and_parse(ats, slug, live_config):
    source = SOURCES[ats](Http(delay_s=1.0), live_config)
    keywords = live_config.search.model_copy(update={"title_keywords": ["engineer", "manager"]})
    source.search = keywords
    records = list(source.collect_company(Company(name=slug, ats=ats, slug=slug)))
    for record in records[:3]:
        assert SOURCES[ats].parse(record).title
