"""Ashby public job boards: one board per company, no key, salary data when published.

Endpoint: https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true
"""

from __future__ import annotations

from collections.abc import Iterator

from jobmarket.config import Company
from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import CompanyBoardSource
from jobmarket.text import html_to_text, is_germany, matches_title, to_date

URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}"
INTERVAL = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}


def locations(job: dict) -> list[str]:
    country = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
    others = [loc.get("location") for loc in job.get("secondaryLocations") or []]
    return [x for x in (job.get("location"), country, *others) if x]


class Ashby(CompanyBoardSource):
    name = "ashby"

    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        data = self.http.get_json(
            URL.format(slug=company.slug), params={"includeCompensation": "true"}
        )
        for job in data.get("jobs", []):
            if job.get("isListed") is False:
                continue
            if not matches_title(job.get("title", ""), self.search.title_keywords):
                continue
            if not is_germany(*locations(job)):
                continue
            yield self.record(job["id"], job.get("jobUrl"), {**job, "company": company.name})

    @staticmethod
    def parse(record: RawRecord) -> Job:
        job = record.payload
        salary = next(
            (
                part
                for part in (job.get("compensation") or {}).get("summaryComponents") or []
                if part.get("compensationType") == "Salary"
            ),
            {},
        )
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=job["title"],
            company=job.get("company"),
            location=job.get("location"),
            country="DE",
            remote=job.get("isRemote") or job.get("workplaceType") == "Remote" or None,
            posted_at=to_date(job.get("publishedAt")),
            employment_type=job.get("employmentType"),
            salary_min=salary.get("minValue"),
            salary_max=salary.get("maxValue"),
            salary_currency=salary.get("currencyCode"),
            salary_period=INTERVAL.get(salary.get("interval", "")),
            description=job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml")),
        )
