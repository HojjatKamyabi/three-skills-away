# jobmarket: AI and data-engineering jobs in Germany

[![CI](https://github.com/HojjatKamyabi/three-skills-away/actions/workflows/ci.yml/badge.svg)](https://github.com/HojjatKamyabi/three-skills-away/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A small, reproducible tool that collects AI, ML and data-engineering job ads in Germany
from public sources, stores every run unchanged, and shows the market in a
dashboard. An optional LLM step extracts required skills and seniority.

> **Status:** `3.0.0-alpha.3`, a rewrite of the earlier LinkedIn/Airflow pipeline.
> Collection, storage, configurable AI extraction and the dashboard work; daily collecting, a
> measured extraction quality and a small public website are next (see [Roadmap](#roadmap)).

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs the right
Python for you).

```bash
git clone https://github.com/HojjatKamyabi/three-skills-away.git
cd three-skills-away
uv sync --all-extras            # install everything from uv.lock

uv run jobmarket collect        # fetch new jobs, save raw files, load the database
uv run jobmarket app            # open the dashboard in your browser
```

A run takes about seven minutes, because the tool waits one to three seconds between requests. It
says at the end if a source failed or was cut short by a limit.

## Commands

| Command | What it does |
| --- | --- |
| `jobmarket collect` | Fetch matching jobs from all enabled sources into `data/raw/<run_id>/`, then load them |
| `jobmarket load` | Load raw runs that are not in the database yet |
| `jobmarket load --rebuild` | Rebuild the database from all raw runs (e.g. after a parser fix) |
| `jobmarket stats` | Jobs per source, unique jobs, first and last seen |
| `jobmarket extract` | Extract the configured fields with an LLM; cached, so re-runs are free ([guide](docs/extraction.md)) |
| `jobmarket extract --dry-run` | Count the LLM calls a run would make, without making them |
| `jobmarket skills` | Most frequent skills, and which are not yet in `config/skills.yaml` |
| `jobmarket path --role data-engineer --know python,sql` | Which three skills to learn next, and how many jobs each brings within reach ([how it works](docs/learning-path.md)) |
| `jobmarket gold draw`, `labels`, `score` | Measure the extraction against 100 hand-labelled ads ([guide](docs/gold-set.md)) |
| `jobmarket app` | Open the Streamlit dashboard |

Add `--config path/to/file.yaml` to use other settings, and `-v` for more detail.

## Settings

Everything is in [`config/config.yaml`](config/config.yaml): search keywords, the words a
job title must match, posting age, limits per source, which sources are on, and the
LLM provider, model and fields to extract. Company job boards are listed in
[`config/companies.yaml`](config/companies.yaml); add a company with its board name (`slug`)
to include it.

## AI extraction

`jobmarket extract` asks a language model for the fields you choose (required skills, role,
seniority, German level, remote policy, salary, … or your own) and stores them per job.
It works with OpenRouter, OpenAI, a local [Ollama](https://ollama.com) or any
OpenAI-compatible server; switching is one line in the config. Every answer is cached in
`data/llm_cache/`, so a second run costs nothing and returns the same result.
See [docs/extraction.md](docs/extraction.md).

## Sources

| Source | Access | Notes |
| --- | --- | --- |
| [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) | Public API | Feed of tech and English-language jobs; filtered locally. Free for non-commercial use, with a link back |
| Greenhouse, Ashby, Lever, Personio | Public company job boards | 207 employers with jobs in Germany, listed in [`config/companies.yaml`](config/companies.yaml); Ashby often includes salary |
| Bundesagentur für Arbeit | **Paused** | Largest German job database. Its terms forbid automated collection, so it is switched off until it gives permission |

A source is used only if both its `robots.txt` and its terms allow it. That is why the
Bundesagentur is paused ([decision 0004](docs/decisions/0004-pause-arbeitsagentur.md)) and
LinkedIn is not collected ([decision 0002](docs/decisions/0002-retire-automated-linkedin-collection.md)).
How each source was chosen is in [decision 0001](docs/decisions/0001-job-sources.md).

## Data and reproducibility

- **Raw store:** each run is a folder in `data/raw/` with what every source returned and a
  `run.json` holding the version and full settings. These files are never changed
  ([format](docs/raw-format.md)).
- **Database:** `data/jobs.duckdb` is built from the raw store and can be rebuilt at any
  time. Each job keeps `first_seen` and `last_seen`; the `jobs_unique` view counts an ad
  once when it appears on several sources.
- **LLM cache:** `data/llm_cache/` keeps every model answer with the model that gave it, so
  extracted fields can be rebuilt without new calls.
- **Pinned dependencies:** `uv.lock` fixes every package version.
- **Personal data:** recruiter details are not saved; e-mail addresses and phone numbers are
  removed from ad texts. `data/` is ignored by Git, and only aggregated results should be
  shared.

You can query the database directly, e.g. from Python or R (`duckdb` package):

```sql
SELECT company, count(*) AS jobs FROM jobs_unique GROUP BY company ORDER BY jobs DESC;
```

## Development

```bash
uv run pytest                    # offline tests, a few seconds
uv run pytest -m live            # a few real requests per source
uv run pre-commit install        # lint and format checks before each commit
```

A GitHub Actions workflow collects every day into private storage; its setup is described in
[deploy/README.md](deploy/README.md).

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and how to add a source.

## Roadmap

1. ~~Clean foundation~~ and ~~sources and raw format~~
2. ~~AI extraction v2: custom fields, any OpenAI-compatible provider, caching, skill aliases~~ (this release)
3. Daily collecting, from more companies and for all AI and data roles
4. Must-have skills told apart from nice-to-have ones, and measured on 100 hand-labelled ads
5. A small public website, *Three Skills Away*: which skills to learn next, and how many more
   jobs they bring within reach ([decision 0005](docs/decisions/0005-thin-public-website.md))
6. Later: a map by state, trends and analysis reports, and a v3.0.0 release with a citable DOI

## History

Versions up to `v2.1.0` were a LinkedIn-only pipeline with Airflow, PostgreSQL and Power
BI/Streamlit dashboards. That code is in the git history; see [CHANGELOG.md](CHANGELOG.md).

## Licence and citation

MIT, see [LICENSE](LICENSE). To cite, use [CITATION.cff](CITATION.cff).
This is a personal research project, not affiliated with any of the sources.
