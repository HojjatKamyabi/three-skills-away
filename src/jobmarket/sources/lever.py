"""Lever public job boards: one board per company, no key.

Endpoint: https://api.lever.co/v0/postings/{slug}?mode=json, or api.eu.lever.co for companies
on Lever's EU site. Docs: https://github.com/lever/postings-api
"""

from __future__ import annotations

from collections.abc import Iterator

import requests

from jobmarket.config import Company
from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import CompanyBoardSource
from jobmarket.text import html_to_text, is_germany, to_date

SITES = ("https://api.lever.co", "https://api.eu.lever.co")
INTERVAL = {"per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour"}


def locations(job: dict) -> list[str]:
    places = job.get("categories") or {}
    country = "Germany" if job.get("country") == "DE" else None
    return [x for x in (places.get("location"), *(places.get("allLocations") or []), country) if x]


class Lever(CompanyBoardSource):
    name = "lever"

    def postings(self, slug: str) -> list[dict]:
        """A company is on one of Lever's two sites; the other one answers 404."""
        for site in SITES:
            try:
                return self.http.get_json(f"{site}/v0/postings/{slug}", params={"mode": "json"})
            except requests.HTTPError as err:
                if err.response is None or err.response.status_code != 404 or site == SITES[-1]:
                    raise
        return []

    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        for job in self.postings(company.slug):
            if not self.title_matches(job.get("text")):
                continue
            if not is_germany(*locations(job)):
                continue
            yield self.record(job["id"], job.get("hostedUrl"), {**job, "company": company.name})

    @staticmethod
    def parse(record: RawRecord) -> Job:
        job = record.payload
        places = job.get("categories") or {}
        salary = job.get("salaryRange") or {}
        # The requirements are in "lists", apart from the text before and after them.
        parts = [job.get("description")]
        parts += [f"<h3>{x.get('text')}</h3>{x.get('content')}" for x in job.get("lists") or []]
        parts.append(job.get("additional"))
        created = job.get("createdAt")
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=job["text"].strip(),
            company=job.get("company"),
            location=places.get("location"),
            country="DE",
            remote=job.get("workplaceType") == "remote" or None,
            posted_at=to_date(created / 1000 if created else None),  # milliseconds
            employment_type=places.get("commitment"),
            salary_min=salary.get("min"),
            salary_max=salary.get("max"),
            salary_currency=salary.get("currency"),
            salary_period=INTERVAL.get(salary.get("interval", "")),
            description="\n\n".join(text for text in map(html_to_text, parts) if text),
        )
