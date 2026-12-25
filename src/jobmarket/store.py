"""The database: one DuckDB file built from the raw store.

The database is a cache. It can always be deleted and rebuilt: jobs from the raw files
(``jobmarket load --rebuild``) and extracted fields from the LLM cache (``jobmarket extract``).
So there are no migrations: when the schema changes, ``SCHEMA_VERSION`` goes up and the CLI
rebuilds the database automatically.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from jobmarket.models import SCHEMA_VERSION, Job
from jobmarket.text import dedupe_key

TABLES = """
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

-- One row per job: the fields the LLM extracted (data, as JSON) and the skills mapped to
-- canonical names: all of them, the must-haves as a list of groups (one skill of a group is
-- enough) and the nice-to-haves. Rebuilt from data/llm_cache by `jobmarket extract` at no cost.
CREATE TABLE IF NOT EXISTS extractions (
    uid VARCHAR PRIMARY KEY,
    cache_key VARCHAR,
    provider VARCHAR,
    model_requested VARCHAR,
    model_served VARCHAR,
    prompt_hash VARCHAR,
    extracted_at TIMESTAMP,
    data VARCHAR,
    skills VARCHAR,
    must_have_skills VARCHAR,
    nice_to_have_skills VARCHAR,
    target_role VARCHAR
);

-- One row per real job: the same ad posted on several sources counts once.
CREATE OR REPLACE VIEW jobs_unique AS
SELECT * EXCLUDE (rn) FROM (
    SELECT j.*,
           count(*) OVER (PARTITION BY dedupe_key) AS n_postings,
           row_number() OVER (PARTITION BY dedupe_key ORDER BY first_seen, uid) AS rn
    FROM jobs AS j
) WHERE rn = 1;

-- Unique jobs with the most used extracted fields as columns (NULL if not extracted).
CREATE OR REPLACE VIEW job_fields AS
SELECT j.*,
       json_extract_string(e.data, '$.role') AS role,
       e.target_role,
       json_extract_string(e.data, '$.seniority') AS seniority,
       json_extract_string(e.data, '$.remote_policy') AS remote_policy,
       json_extract_string(e.data, '$.german_level') AS german_level,
       json_extract_string(e.data, '$.ad_language') AS ad_language,
       e.skills,
       e.must_have_skills,
       e.nice_to_have_skills,
       e.data AS extracted,
       e.model_served
FROM jobs_unique AS j
LEFT JOIN extractions AS e USING (uid);
"""

JOB_COLUMNS = [
    "uid", "source", "source_id", "url", "title", "company", "location", "country", "remote",
    "posted_at", "employment_type", "salary_min", "salary_max", "salary_currency",
    "salary_period", "description", "dedupe_key", "first_seen", "last_seen", "first_run",
    "last_run",
]  # fmt: skip

# New job: insert. Known job: keep first_seen, move last_seen forward, and keep the content
# (title, description, ...) from the most recent run, so ads edited by employers stay current.
# All jobs of a run go in as one JSON list: row by row, a run of 500 jobs takes 10 s, not 0.3 s.
_NEWER = "excluded.last_seen >= jobs.last_seen"
UPSERT_JOB = f"""
INSERT INTO jobs ({", ".join(JOB_COLUMNS)})
SELECT {", ".join(JOB_COLUMNS)}
FROM (SELECT unnest(from_json(?::JSON, ?), recursive := true))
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
        # Check the version before touching other tables: an old file may have other columns.
        self.con.execute("CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR)")
        found = self.con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if found is not None and int(found[0]) != SCHEMA_VERSION:
            self.con.close()  # release the file so it can be deleted and rebuilt
            raise SchemaMismatch(
                f"{path} uses schema {found[0]}, this version needs {SCHEMA_VERSION}. "
                "Any jobmarket command rebuilds it from the raw files automatically."
            )
        self.con.execute(TABLES)
        if found is None:
            self.con.execute("INSERT INTO meta VALUES ('schema_version', ?)", [SCHEMA_VERSION])

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def loaded_runs(self) -> set[str]:
        return {row[0] for row in self.con.execute("SELECT run_id FROM runs").fetchall()}

    def save_jobs(self, jobs: list[Job], run_id: str, seen_at: datetime) -> None:
        seen = seen_at.isoformat(sep=" ")
        rows = {}  # one row per job: if a run has an ad twice, the later one counts
        for job in jobs:
            values = job.model_dump(mode="json")
            key = dedupe_key(job.title, job.company, job.location)
            row = [job.uid, *(values[c] for c in JOB_COLUMNS[1:16]), key, seen, seen]
            rows[job.uid] = dict(zip(JOB_COLUMNS, [*row, run_id, run_id], strict=True))
        if rows:
            types = dict(
                self.con.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_name = 'jobs'"
                ).fetchall()
            )
            self.con.execute(UPSERT_JOB, [json.dumps(list(rows.values())), json.dumps([types])])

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
        """Empty the tables built from raw files. Extractions stay (they are rebuilt anyway)."""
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
