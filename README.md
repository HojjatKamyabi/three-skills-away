# jobmarket: AI and data-engineering jobs in Germany

[![CI](https://github.com/HojjatKamyabi/Linkedin_Market_Analysis/actions/workflows/ci.yml/badge.svg)](https://github.com/HojjatKamyabi/Linkedin_Market_Analysis/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A small, reproducible tool that collects AI, ML and data-engineering job ads in Germany
from official and public sources, stores every run unchanged, and shows the market in a
dashboard. An optional LLM step extracts required skills and seniority.

> **Status:** `3.0.0-alpha.2`, a rewrite of the earlier LinkedIn/Airflow pipeline.
> Collection, storage and the dashboard work; better AI extraction, a browser extension and
> an evaluation of extraction quality are next (see [Roadmap](#roadmap)).

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs the right
Python for you).

```bash
git clone https://github.com/HojjatKamyabi/Linkedin_Market_Analysis.git
cd Linkedin_Market_Analysis
uv sync --all-extras            # install everything from uv.lock

uv run jobmarket collect        # fetch new jobs, save raw files, load the database
uv run jobmarket app            # open the dashboard in your browser
```

A first run takes a few minutes, because the tool waits one second between requests.

## Commands

| Command | What it does |
| --- | --- |
| `jobmarket collect` | Fetch matching jobs from all enabled sources into `data/raw/<run_id>/`, then load them |
| `jobmarket load` | Load raw runs that are not in the database yet |
| `jobmarket load --rebuild` | Rebuild the database from all raw runs (e.g. after a parser fix) |
| `jobmarket stats` | Jobs per source, unique jobs, first and last seen |
| `jobmarket extract` | Extract skills and seniority with an LLM (needs `LLM_API_KEY`, see `.env.example`) |
| `jobmarket app` | Open the Streamlit dashboard |

Add `--config path/to/file.yaml` to use other settings, and `-v` for more detail.

## Settings

Everything is in [`config/config.yaml`](config/config.yaml): search keywords, the title
keywords a job must match, posting age, limits per source, which sources are on, and the
LLM model. Company job boards are listed in [`config/companies.yaml`](config/companies.yaml);
add a company with its board name (`slug`) to include it.

## Sources

| Source | Access | Notes |
| --- | --- | --- |
| [Bundesagentur für Arbeit](https://github.com/bundesAPI/jobsuche-api) | Public API | Largest German job database; keyword search plus full ad text |
| [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) | Public API | Feed of tech and English-language jobs; filtered locally |
| Greenhouse, Ashby, Personio | Public company job boards | Where tech companies post first; Ashby often includes salary |

All of them allow automated access in their `robots.txt`. LinkedIn does not
([decision 0002](docs/decisions/0002-retire-automated-linkedin-collection.md)); it will be
covered through user-driven capture in the browser extension. How each source was chosen
is in [decision 0001](docs/decisions/0001-job-sources.md).

## Data and reproducibility

- **Raw store:** each run is a folder in `data/raw/` with what every source returned and a
  `run.json` holding the version and full settings. These files are never changed
  ([format](docs/raw-format.md)).
- **Database:** `data/jobs.duckdb` is built from the raw store and can be rebuilt at any
  time. Each job keeps `first_seen` and `last_seen`; the `jobs_unique` view counts an ad
  once when it appears on several sources.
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

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and how to add a source.

## Roadmap

1. ~~Clean foundation~~ and ~~sources and raw format~~ (this release)
2. AI extraction v2: custom fields, any OpenAI-compatible provider, caching, skill aliases
3. Browser extension: settings page, capture from StepStone, Indeed and LinkedIn
4. Evaluation: about 100 hand-labelled ads, precision/recall/F1 per field and model
5. Trends, analysis reports (Quarto, R/Python) and weekly scheduled runs
6. v3.0.0 release with documentation and a citable DOI

## History

Versions up to `v2.1.0` were a LinkedIn-only pipeline with Airflow, PostgreSQL and Power
BI/Streamlit dashboards. That code is in the git history; see [CHANGELOG.md](CHANGELOG.md).

## Licence and citation

MIT, see [LICENSE](LICENSE). To cite, use [CITATION.cff](CITATION.cff).
This is a personal research project, not affiliated with any of the sources.
