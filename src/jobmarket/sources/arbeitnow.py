"""Arbeitnow job board API: a free feed of all jobs, newest first, with no search parameters.

Endpoint: https://www.arbeitnow.com/api/job-board-api?page=N (no key).
Terms ask users not to abuse it, so we read only a few pages per run.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import Source
from jobmarket.text import html_to_text, is_germany, matches_title, to_date

URL = "https://www.arbeitnow.com/api/job-board-api"


class Arbeitnow(Source):
    name = "arbeitnow"

    def collect(self) -> Iterator[RawRecord]:
        oldest = datetime.now(timezone.utc) - timedelta(days=self.search.max_age_days)
        for page in range(1, self.config.sources.arbeitnow.max_pages + 1):
            data = self.http.get_json(URL, params={"page": page})
            jobs = data.get("data") or []
            for job in jobs:
                if not matches_title(job.get("title", ""), self.search.title_keywords):
                    continue
                if not is_germany(job.get("location")):
                    continue
                yield self.record(job["slug"], job.get("url"), job)
            # The feed is sorted newest first: stop once we reach jobs older than max_age_days.
            too_old = jobs and jobs[-1].get("created_at", 0) < oldest.timestamp()
            if not jobs or too_old or not data.get("links", {}).get("next"):
                return

    @staticmethod
    def parse(record: RawRecord) -> Job:
        job = record.payload
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=job["title"],
            company=job.get("company_name"),
            location=job.get("location"),
            country="DE",
            remote=job.get("remote"),
            posted_at=to_date(job.get("created_at")),
            employment_type=", ".join(job.get("job_types") or []) or None,
            description=html_to_text(job.get("description")),
        )
