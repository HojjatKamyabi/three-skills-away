"""Greenhouse public job boards: one board per company, no key.

Endpoint: https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
"""

from __future__ import annotations

from collections.abc import Iterator

from jobmarket.config import Company
from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import CompanyBoardSource
from jobmarket.text import html_to_text, is_germany, matches_title, to_date

URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"


class Greenhouse(CompanyBoardSource):
    name = "greenhouse"

    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        data = self.http.get_json(URL.format(slug=company.slug), params={"content": "true"})
        for job in data.get("jobs", []):
            location = (job.get("location") or {}).get("name")
            if not matches_title(job.get("title", ""), self.search.title_keywords):
                continue
            if not is_germany(location):
                continue
            # "metadata" holds internal fields such as the recruiter's name and e-mail: not kept.
            job = {k: v for k, v in job.items() if k != "metadata"}
            yield self.record(job["id"], job.get("absolute_url"), {**job, "company": company.name})

    @staticmethod
    def parse(record: RawRecord) -> Job:
        job = record.payload
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=job["title"].strip(),
            company=job.get("company") or job.get("company_name"),
            location=(job.get("location") or {}).get("name"),
            country="DE",
            posted_at=to_date(job.get("first_published") or job.get("updated_at")),
            description=html_to_text(job.get("content")),
        )
