"""Arbeitnow job board API: a free feed of about one week of jobs, with no search parameters.

Endpoint: https://www.arbeitnow.com/api/job-board-api?page=N (no key).

Each page comes from a cache that can be days old, so the pages do not fit together: on
2026-12-22, ads from that day were spread over pages 1 to 18. So a run reads the whole feed
(26 pages that day) instead of stopping at the first old ad, with a pause between the pages,
because the feed answers "too many requests" to a fast reader.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import requests

from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import Source
from jobmarket.text import html_to_text, is_germany, to_date

URL = "https://www.arbeitnow.com/api/job-board-api"


class Arbeitnow(Source):
    name = "arbeitnow"

    def collect(self) -> Iterator[RawRecord]:
        settings = self.config.sources.arbeitnow
        oldest = datetime.now(timezone.utc) - timedelta(days=self.search.max_age_days)
        seen: set[str] = set()  # an ad can be on two pages
        for page in range(1, settings.max_pages + 1):
            if page > 1:
                time.sleep(settings.page_delay_s)
            try:
                data = self.http.get_json(URL, params={"page": page})
            except requests.HTTPError as err:
                status = err.response.status_code if err.response is not None else None
                if page == 1 or status != 429:
                    raise
                self.incomplete = (
                    f"too many requests at page {page}: the pages from there are missing"
                )
                return
            jobs = data.get("data") or []
            for job in jobs:
                if job["slug"] in seen or not self.title_matches(job.get("title")):
                    continue
                if not is_germany(job.get("location")):
                    continue
                seen.add(job["slug"])
                yield self.record(job["slug"], job.get("url"), job)
            all_old = all(job.get("created_at", 0) < oldest.timestamp() for job in jobs)
            if all_old or not data.get("links", {}).get("next"):
                return
        self.incomplete = f"stopped at max_pages ({settings.max_pages}): the feed has more pages"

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
