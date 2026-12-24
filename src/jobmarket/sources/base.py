"""What every source adapter looks like.

A source does two things, kept apart on purpose:

- ``collect()`` talks to the network and yields ``RawRecord`` objects (only matching jobs).
- ``parse()`` turns one raw record into a ``Job``. It never touches the network, so it can be
  re-run on old raw files and tested with saved fixtures.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any, ClassVar

from jobmarket.config import Company, Config, load_companies
from jobmarket.http import Http
from jobmarket.models import Job, RawRecord
from jobmarket.text import matches_title

log = logging.getLogger(__name__)


class Source(ABC):
    name: ClassVar[str]

    def __init__(self, http: Http, config: Config):
        self.http = http
        self.config = config
        self.search = config.search
        # Why the source stopped before it had read everything; None if it read it all.
        self.incomplete: str | None = None

    @abstractmethod
    def collect(self) -> Iterator[RawRecord]:
        """Yield raw records for jobs that match the search settings."""

    @staticmethod
    @abstractmethod
    def parse(record: RawRecord) -> Job:
        """Turn one raw record into a Job (no network)."""

    def title_matches(self, title: str | None) -> bool:
        """True if the title has a keyword, or a topic and a role anywhere in it."""
        search = self.search
        return matches_title(title, search.title_keywords) or (
            matches_title(title, search.title_topics) and matches_title(title, search.title_roles)
        )

    def record(self, source_id: str, url: str | None, payload: dict[str, Any]) -> RawRecord:
        return RawRecord(
            source=self.name,
            source_id=str(source_id),
            fetched_at=datetime.now(timezone.utc),
            url=url,
            payload=payload,
        )


class CompanyBoardSource(Source):
    """A source made of one public job board per company, listed in ``companies.yaml``."""

    def companies(self) -> list[Company]:
        return [c for c in load_companies(self.config.companies_file) if c.ats == self.name]

    def collect(self) -> Iterator[RawRecord]:
        companies = self.companies()
        failed: list[str] = []
        for company in companies:
            try:
                yield from self.collect_company(company)
            except Exception as err:
                # A renamed, closed or broken board must not stop the other companies.
                log.warning(
                    "%s: skipping %s (%s: %s)", self.name, company.slug, type(err).__name__, err
                )
                failed.append(f"{company.slug} ({type(err).__name__})")
                self.incomplete = (
                    f"{len(failed)} of {len(companies)} boards could not be read: "
                    + ", ".join(failed)
                )

    @abstractmethod
    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        """Yield raw records for one company's matching jobs."""
