# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [3.0.0-alpha.2] — Phases 1 and 2

A rewrite: from a LinkedIn-only Airflow pipeline to a small Python package for AI and
data-engineering jobs in Germany. Phase 1 (clean foundation) and Phase 2 (sources and raw
format) are released together, so there is no separate alpha.1.

### Added

- `jobmarket` package with a command line: `collect`, `load`, `stats`, `extract`, `app`.
- Sources: Bundesagentur für Arbeit API, Arbeitnow, and company job boards on Greenhouse,
  Ashby and Personio (company list in `config/companies.yaml`).
- Raw store: one folder per run with `run.json` (version, full settings, counts, errors).
- DuckDB database rebuilt from raw files; `first_seen` / `last_seen` per job;
  `jobs_unique` view that counts cross-posted ads once.
- Personal data removal: recruiter metadata is not saved; e-mails and phone numbers are
  removed from descriptions.
- Shared schema.org JobPosting parser (`jobmarket.jsonld`), for the browser extension.
- JSON Schemas in `schemas/`, raw format documentation, decision records in `docs/decisions/`.
- Tests on saved fixtures (no network), weekly live canary, CI on Linux and Windows,
  pre-commit hooks, Dependabot.

### Changed

- One settings file, `config/config.yaml`, replaces the `.env` search settings.
- The LLM step stores the model that actually answered (`model_served`) and a prompt version.
- The dashboard reads DuckDB and shows each job once, with source, salary and first-seen trend.

### Removed

- Automated LinkedIn collection (see `docs/decisions/0002-retire-automated-linkedin-collection.md`).
- Docker Compose, Airflow, PostgreSQL, Selenium, the setup scripts and the Power BI file.
  They remain in the git history (tag `v2.1.0`); an optional Airflow wrapper returns in Phase 6.

## [2.0.0] and earlier

LinkedIn-only pipeline with Airflow, PostgreSQL and LLM skill extraction. See the git history.
