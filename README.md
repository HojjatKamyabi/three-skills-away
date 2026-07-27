# LinkedIn Job Market Analysis

A data pipeline for studying technical skill demand in the German job market.

The project collects public LinkedIn job listings, extracts skills and seniority levels with a language model, stores the results in PostgreSQL, and presents them in a Streamlit dashboard.

## Screenshots

### Airflow pipeline

![Screenshot of the successful airflow dag](docs/images/airflow.jpg)

### Germany job market dashboard

![Screenshot of the dashboard](docs/images/dashboard.jpg)

## Pipeline

```text
Playwright
→ Raw JSON
→ OpenRouter
→ PostgreSQL
→ Streamlit
```

Apache Airflow runs the pipeline through two tasks:

```text
extract_jobs
→ enrich_and_load_jobs
```

The first task collects job listings and full descriptions with Playwright.

The second task checks for existing records, extracts technical skills and seniority levels, and stores new jobs in PostgreSQL.

Completed JSON batches move to the processed folder. Incomplete batches stay in the raw folder and can be processed again.

## Main features

- Searches for public job listings in Germany
- Extracts full job descriptions with Playwright
- Uses structured model output for skills and seniority
- Checks for duplicates before model calls
- Stores results in PostgreSQL
- Preserves incomplete batches for another attempt
- Runs through Apache Airflow
- Shows results in a Streamlit dashboard

## Technology

- Python 3.10
- Apache Airflow
- Playwright
- OpenRouter
- PostgreSQL
- Docker Compose
- Streamlit
- Plotly
- Pandas

## Setup

### Requirements

You need:

- Docker with Docker Compose
- An OpenRouter API key

### Windows

```powershell
.\scripts\setup.ps1
```

### Linux and macOS

```bash
chmod +x scripts/setup.sh
./scripts/setup.sh
```

Add your OpenRouter key to `.env`:

```env
LLM_API_KEY=your_openrouter_key
```

Build and start the services:

```bash
docker compose build
docker compose up -d
```

## Access

Airflow:

<http://localhost:8880>

Streamlit:

<http://localhost:8501>

The Airflow username and password are set in `.env`:

```env
AIRFLOW_ADMIN_USERNAME=admin
AIRFLOW_ADMIN_PASSWORD=your_password
```

## Run the pipeline

1. Open Airflow.
2. Find `linkedin_data_pipeline`.
3. Unpause it if needed.
4. Trigger a new run.
5. Wait for both tasks to finish.
6. Open Streamlit and refresh the data.

## Search settings

The default search looks for Data Engineer jobs in Germany:

```env
LINKEDIN_JOB_TITLE=Data Engineer
LINKEDIN_LOCATION=Germany
MAX_JOBS_TO_EXTRACT=3
```

You can change the job title and limit in `.env`.

After changing these settings, recreate the scheduler:

```bash
docker compose up -d --force-recreate airflow_scheduler
```

Then trigger a new Airflow run.

## Dashboard

The dashboard includes:

- Total jobs
- Unique companies
- Unique technical skills
- Seniority levels
- Top skills
- Top hiring companies
- Company and seniority filters
- Search by title, company, or location

The dashboard reads from the `linkedin_germany` database.

## Data handling

- Secrets stay in `.env`
- `.env` is ignored by Git
- Existing jobs are checked before model calls
- Completed batches move to `data/processed`
- Incomplete batches remain in `data/raw`
- Job descriptions and full links are not shown in the dashboard

## Limitations

- LinkedIn may change its public page structure
- Some job pages may fail to load
- Free OpenRouter models may fail temporarily
- Job locations may use different regional names
- The default batch size is intentionally small

This project was built for learning, research, and portfolio use.
