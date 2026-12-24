"""The two data shapes every part of the project shares.

- ``RawRecord``: one item exactly as a source returned it, plus where and when it was fetched.
  Raw records are written once to ``data/raw/<run_id>/<source>.jsonl`` and never changed.
- ``Job``: one job ad in the common schema. Jobs are always rebuilt from raw records, so
  improving a parser and re-running ``jobmarket load --rebuild`` updates every past run.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

# Bump this when the database tables change; the CLI then rebuilds the database from raw files.
SCHEMA_VERSION = 3


class RawRecord(BaseModel):
    """One item as returned by a source (JSON payload; XML sources keep their XML as text)."""

    source: str
    source_id: str
    fetched_at: datetime
    url: str | None = None
    payload: dict[str, Any]


class Job(BaseModel):
    """One job ad in the common schema shared by all sources."""

    source: str
    source_id: str
    url: str | None = None
    title: str
    company: str | None = None
    location: str | None = None
    country: str | None = None
    remote: bool | None = None
    posted_at: date | None = None
    employment_type: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = Field(default=None, description="year, month or hour")
    description: str = ""

    @property
    def uid(self) -> str:
        """Stable id across runs: the source name plus the source's own id."""
        return f"{self.source}:{self.source_id}"
