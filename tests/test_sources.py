"""Each source: collect() keeps only matching jobs, parse() maps fields correctly."""

from datetime import date

from conftest import DETAIL_REF, FakeHttp

from jobmarket.sources import SOURCES


def collect(name, config, http=None):
    return list(SOURCES[name](http or FakeHttp(), config).collect())


def test_arbeitsagentur_filters_titles_and_fetches_details(config):
    records = collect("arbeitsagentur", config)
    # 5 queries all return the same 3 fixture ads: 2 match the titles, duplicates are dropped.
    assert [r.source_id for r in records] == [DETAIL_REF, "13644-290571-S"]
    assert records[0].payload["detail"] is not None
    assert records[1].payload["detail"] is None  # detail call failed: search result kept

    job = SOURCES["arbeitsagentur"].parse(records[0])
    assert job.title == "Data Engineer (m/w/d) Geodatenmanagement"
    assert job.company == "aconium GmbH"
    assert job.location == "Berlin, BERLIN"
    assert job.posted_at == date(2026, 9, 10)
    assert (job.salary_min, job.salary_max, job.salary_period) == (54000, 75000, "year")
    assert "Airflow" in job.description
    assert job.url.endswith(DETAIL_REF)

    partner = SOURCES["arbeitsagentur"].parse(records[1])
    assert partner.url.startswith("https://www.get-in-it.de/")
    assert partner.remote is True and partner.description == ""


def test_arbeitnow_keeps_matching_german_jobs(config):
    records = collect("arbeitnow", config)
    assert [r.source_id for r in records] == ["senior-analytics-engineer-finom-berlin-100001"]
    job = SOURCES["arbeitnow"].parse(records[0])
    assert job.company == "Finom"
    assert job.description == "You will own our dbt models & metrics.\n- SQL\n- Python"
    assert job.posted_at == date(2026, 10, 8)


def test_greenhouse_drops_recruiter_metadata_and_skips_closed_boards(config):
    http = FakeHttp()
    records = collect("greenhouse", config, http)
    assert [r.source_id for r in records] == ["7814021003"]
    assert "metadata" not in records[0].payload
    assert "jane.doe" not in records[0].model_dump_json()
    assert any("boards/gone" in url for url in http.calls)  # tried, failed, skipped

    job = SOURCES["greenhouse"].parse(records[0])
    assert (job.title, job.company, job.location) == (
        "Senior Data Engineer",
        "Celonis",
        "Munich, Germany",
    )
    assert job.description == "Build data pipelines with Spark & Kafka."
    assert job.posted_at == date(2026, 7, 23)


def test_ashby_reads_salary(config):
    records = collect("ashby", config)
    assert len(records) == 1
    job = SOURCES["ashby"].parse(records[0])
    assert job.title == "AI Engineer - m/f/d"
    assert (job.salary_min, job.salary_max, job.salary_currency, job.salary_period) == (
        77000, 90000, "EUR", "year",
    )  # fmt: skip


def test_personio_joins_description_sections(config):
    records = collect("personio", config)
    assert [r.source_id for r in records] == ["1834171"]
    job = SOURCES["personio"].parse(records[0])
    assert job.location == "Munich, Berlin"
    assert job.url == "https://personio.jobs.personio.de/job/1834171"
    assert "- Own the data platform" in job.description
    assert "7+ years with Python & SQL." in job.description
    assert job.employment_type == "permanent, full-time"
