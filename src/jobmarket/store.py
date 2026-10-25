"""The database: one DuckDB file built from the raw store.

The database is a cache. It can always be deleted and rebuilt with ``jobmarket load --rebuild``,
so there are no migrations: when the schema changes, ``SCHEMA_VERSION`` goes up and the store
asks for a rebuild.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from jobmarket.models import SCHEMA_VERSION, Job
from jobmarket.text import dedupe_key

TABLES = """
CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR);

CREATE TABLE IF NOT EXISTS runs (
    run_id VARCHAR PRIMARY KEY,
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    version VARCHAR,
    manifest VARCHAR,
    loaded_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    uid VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    source_id VARCHAR NOT NULL,
    url VARCHAR,
    title VARCHAR NOT NULL,
    company VARCHAR,
    location VARCHAR,
    country VARCHAR,
    remote BOOLEAN,
    posted_at DATE,
    employment_type VARCHAR,
    salary_min DOUBLE,
    salary_max DOUBLE,
    salary_currency VARCHAR,
    salary_period VARCHAR,
    description VARCHAR,
    dedupe_key VARCHAR,
    first_seen TIMESTAMP,
    last_seen TIMESTAMP,
    first_run VARCHAR,
    last_run VARCHAR
);

CREATE TABLE IF NOT EXISTS extractions (
    uid VARCHAR PRIMARY KEY,
    required_skills VARCHAR,
    seniority_level VARCHAR,
    model_requested VARCHAR,
    model_served VARCHAR,
    prompt_version VARCHAR,
    extracted_at TIMESTAMP
);

-- One row per real job: the same ad posted on several sources counts once.
CREATE OR REPLACE VIEW jobs_unique AS
SELECT * EXCLUDE (rn) FROM (
    SELECT j.*,
           count(*) OVER (PARTITION BY dedupe_key) AS n_postings,
           row_number() OVER (PARTITION BY dedupe_key ORDER BY first_seen, uid) AS rn
    FROM jobs AS j
) WHERE rn = 1;
"""

JOB_COLUMNS = [
    "uid", "source", "source_id", "url", "title", "company", "location", "country", "remote",
    "posted_at", "employment_type", "salary_min", "salary_max", "salary_currency",
    "salary_period", "description", "dedupe_key", "first_seen", "last_seen", "first_run",
    "last_run",
]  # fmt: skip

# New job: insert. Known job: keep first_seen, move last_seen forward, and keep the content
# (title, description, ...) from the most recent run, so ads edited by employers stay current.
_NEWER = "excluded.last_seen >= jobs.last_seen"
UPSERT_JOB = f"""
INSERT INTO jobs ({", ".join(JOB_COLUMNS)})
VALUES ({", ".join("?" for _ in JOB_COLUMNS)})
ON CONFLICT (uid) DO UPDATE SET
    {
    ", ".join(
        f"{c} = CASE WHEN {_NEWER} THEN excluded.{c} ELSE jobs.{c} END" for c in JOB_COLUMNS[3:17]
    )
},
    first_seen = least(jobs.first_seen, excluded.first_seen),
    last_seen = greatest(jobs.last_seen, excluded.last_seen),
    first_run = CASE WHEN excluded.first_seen < jobs.first_seen
                     THEN excluded.first_run ELSE jobs.first_run END,
    last_run = CASE WHEN {_NEWER} THEN excluded.last_run ELSE jobs.last_run END
"""


class SchemaMismatch(RuntimeError):
    pass


def utc_naive(value: str | None) -> datetime | None:
    """ISO timestamp -> UTC datetime without time zone (how all times are stored)."""
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone(timezone.utc).replace(tzinfo=None)


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))
        self.con.execute(TABLES)
        found = self.con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if found is None:
            self.con.execute("INSERT INTO meta VALUES ('schema_version', ?)", [SCHEMA_VERSION])
        elif int(found[0]) != SCHEMA_VERSION:
            raise SchemaMismatch(
                f"{path} uses schema {found[0]}, this version needs {SCHEMA_VERSION}. "
                "Delete the file and run `jobmarket load --rebuild` to rebuild it from raw files."
            )

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def loaded_runs(self) -> set[str]:
        return {row[0] for row in self.con.execute("SELECT run_id FROM runs").fetchall()}

    def save_jobs(self, jobs: list[Job], run_id: str, seen_at: datetime) -> None:
        rows = []
        for job in jobs:
            values = job.model_dump()
            key = dedupe_key(job.title, job.company, job.location)
            rows.append(
                [job.uid, *(values[c] for c in JOB_COLUMNS[1:16]), key, seen_at, seen_at]
                + [run_id, run_id]
            )
        if rows:
            self.con.executemany(UPSERT_JOB, rows)

    def save_run(self, manifest: dict) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, now())",
            [
                manifest["run_id"],
                utc_naive(manifest.get("started_at")),
                utc_naive(manifest.get("finished_at")),
                manifest.get("version"),
                json.dumps(manifest, default=str),
            ],
        )

    def reset(self) -> None:
        """Empty the tables built from raw files (extractions are kept: they cost money)."""
        self.con.execute("DELETE FROM jobs; DELETE FROM runs;")

    def counts(self) -> list[tuple]:
        """Jobs per source, with how many are unique across sources."""
        return self.con.execute(
            """
            SELECT source, count(*) AS jobs,
                   count(*) FILTER (WHERE uid IN (SELECT uid FROM jobs_unique)) AS unique_jobs,
                   min(first_seen)::DATE AS first_seen, max(last_seen)::DATE AS last_seen
            FROM jobs GROUP BY source ORDER BY jobs DESC
            """
        ).fetchall()
