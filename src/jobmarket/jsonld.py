"""Read schema.org ``JobPosting`` data from a job page's HTML.

Many job sites (StepStone, Indeed, LinkedIn, company career pages) embed the ad as JSON-LD for
Google for Jobs: https://developers.google.com/search/docs/appearance/structured-data/job-posting
One parser therefore covers all of them. The browser extension (Phase 4) will use it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from jobmarket.models import Job
from jobmarket.text import html_to_text, to_date

_SCRIPT = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I
)
_PERIOD = {"YEAR": "year", "MONTH": "month", "HOUR": "hour"}


def _candidates(data: Any) -> list[dict]:
    """JSON-LD can be one object, a list, or an object with an '@graph' list."""
    if isinstance(data, list):
        return [item for entry in data for item in _candidates(entry)]
    if isinstance(data, dict):
        return [data, *_candidates(data.get("@graph", []))]
    return []


def find_jobposting(html: str) -> dict | None:
    """Return the first JobPosting object found in the page, or None."""
    for block in _SCRIPT.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for item in _candidates(data):
            kind = item.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                return item
    return None


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def jobposting_to_job(posting: dict, source: str, source_id: str, url: str | None) -> Job:
    """Map a JobPosting object to the common Job schema."""
    address = (_first(posting.get("jobLocation")) or {}).get("address") or {}
    salary = (posting.get("baseSalary") or {}).get("value") or {}
    employment = posting.get("employmentType")
    return Job(
        source=source,
        source_id=source_id,
        url=url or posting.get("url"),
        title=posting.get("title", "").strip(),
        company=(posting.get("hiringOrganization") or {}).get("name"),
        location=address.get("addressLocality") or None,
        country=address.get("addressCountry") or None,
        remote=posting.get("jobLocationType") == "TELECOMMUTE" or None,
        posted_at=to_date(posting.get("datePosted")),
        employment_type=", ".join(employment) if isinstance(employment, list) else employment,
        salary_min=salary.get("minValue") or salary.get("value"),
        salary_max=salary.get("maxValue"),
        salary_currency=(posting.get("baseSalary") or {}).get("currency"),
        salary_period=_PERIOD.get(str(salary.get("unitText", "")).upper()),
        description=html_to_text(posting.get("description")),
    )
