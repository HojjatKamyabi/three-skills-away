# 0003 — Raw files plus one DuckDB file, no database server

- **Status:** accepted
- **Date:** 2026-10-12 (Phases 1–2)

## Context

Version 2 needed Docker Compose with PostgreSQL and Apache Airflow (four containers, a
generated Fernet key, two databases) just to run one search. Setup was the hardest part
for new users, and results could not be traced back to the request that produced them.

## Decision

- **Raw store:** every run writes what each source returned to
  `data/raw/<run_id>/<source>.jsonl`, plus `run.json` with the version, the full settings
  and per-source counts and errors. These files are never changed.
- **Database:** one DuckDB file (`data/jobs.duckdb`), built from the raw store. It is a
  cache: `jobmarket load --rebuild` recreates it, so there are no migrations.
- **Orchestration:** a command line (`jobmarket collect`). Scheduling with cron, Windows
  Task Scheduler, GitHub Actions or a thin Airflow DAG comes later (Phase 6) and only calls
  this command.

## Consequences

- Setup is `uv sync` and one command, on Windows, macOS and Linux.
- Fixing a parser fixes all past runs after a rebuild, which keeps results reproducible.
- DuckDB allows one writer at a time. That is fine for a single-user research tool; a
  shared multi-user deployment would need a server database.
