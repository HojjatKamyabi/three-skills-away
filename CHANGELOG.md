# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Titles for all AI and data roles: data analysts, BI, data science and AI research, in English
  and German. A title now also matches if it has one of `title_topics` (such as "AI") and one of
  `title_roles` (such as "engineer") anywhere in it.
- Lever as a source, and 207 employers instead of 13 in `config/companies.yaml`: start-ups,
  consultancies, industry, energy, retail, health and finance. All boards answered on
  2026-12-22. That day the longer list raised the matching unique jobs from 94 to 454, and those
  for data analysts and BI (counted by title) from 6 to 53.
- The AI tells required skills (`must_have_skills`, with alternatives such as "AWS, Azure or GCP"
  in one group) from welcome ones (`nice_to_have_skills`), and reads the ad's language. They
  replace the flat `technical_skills` list in the default settings; that field still exists.
- A skill that the ad does not contain, in any known spelling, is dropped. `jobmarket extract`
  prints how many and which.
- Four target roles (`target_role`), and broad skills such as machine learning marked in
  `config/skills.yaml`, which now also knows German spellings.
- `jobmarket path`: for a target role and the skills you know, three skills to learn next, with the
  number of jobs within reach after each. It also shows how many jobs ask for German and how many
  are open to juniors. The rule and its settings are in `docs/learning-path.md`.
- `jobmarket gold`: draws 100 ads to label by hand in Label Studio, turns the export into a public
  gold set without any ad text, and scores the AI and a keyword baseline against it, with 95%
  bootstrap intervals. The second half of the ads is used only with `--second-half`. The guide is
  `docs/gold-set.md`, the labelling rules are in `docs/labelling.md`.
- Daily collecting: a GitHub Actions workflow reads all sources every day and keeps the raw files,
  the AI's answers and the database in a private container on Azure. It fails when a source that is
  switched on returns an error or nothing. Setup, cost and upkeep are in `deploy/README.md`.
- Each run records and prints when a source was cut short by a limit or by "too many requests", and
  which company boards did not answer (`incomplete` in `run.json`).

### Fixed

- Arbeitnow is read to the end of its feed. Its pages are not in date order, so stopping after
  5 pages missed about a quarter of the ads of the last three days.
- Personio ads that were only written in German had no text, because only the English feed was
  read. The German feed is now read as well when a text is missing: 71 of 138 ads on 2026-12-22.
- GetYourGuide's board is found again: it moved from Greenhouse to Ashby.
- Umlauts and dashes in Personio ads are no longer broken. Raw files collected before this fix
  keep the broken characters.
- A source that fails halfway keeps what it had already returned, and `run.json` counts it.

### Changed

- The terms of Greenhouse, Lever, Ashby and Personio were read; the result is in
  `docs/decisions/0004-pause-arbeitsagentur.md`.
- The extracted role `research_scientist` is now `ai_researcher`, so that research in other fields
  does not count as AI.
- The prompt and the fields changed, so the next `jobmarket extract` asks the model again for every
  job. Database schema 3: an older database is rebuilt automatically from the raw files.
- Loading a run of 500 jobs takes 0.3 seconds instead of 10, so a rebuild from many runs is quick.
- The limit per source is 1,000 jobs instead of 200.
- The Bundesagentur für Arbeit source is off by default: its terms forbid automated collection
  (see `docs/decisions/0004-pause-arbeitsagentur.md`).

## [3.0.0-alpha.3] — Phase 3: AI extraction v2

### Added

- Field library (skills, role, seniority, experience, education, German/English level, remote
  policy, contract type, salary, visa sponsorship) and custom fields, both chosen in
  `config/config.yaml`. The fields become the prompt and a JSON Schema for the answer.
- Provider presets: `openrouter`, `openai`, `ollama` (local, no key) and `custom`; switching is
  a one-line config change.
- LLM cache in `data/llm_cache/`: every answer is stored once; re-runs make 0 calls and give the
  same result. Changing model, prompt, fields or ad text asks again.
- `config/skills.yaml` maps skill spellings to one name; `jobmarket skills` shows which
  frequent skills are not mapped yet.
- `jobmarket extract --dry-run` and `--limit` to control cost; clear messages for wrong key,
  no credit, unknown model and rate limits.
- `job_fields` view, dashboard filters and charts for role, seniority and skills.
- `docs/extraction.md`: providers, fields, custom fields, reproducibility, troubleshooting.
- Tests with a fake client and with a local OpenAI-compatible server (real `openai` client).

### Changed

- Ads are no longer cut at 4,000 characters. `max_input_chars` (off by default) shortens long
  ads to their beginning plus the requirements section.
- The prompt lives in `prompts/extract.md`; each result stores a hash of the prompt.
- Database schema 2. An older database is rebuilt automatically from the raw files.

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
