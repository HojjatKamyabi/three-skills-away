"""Each source: collect() keeps only matching jobs, parse() maps fields correctly."""

from datetime import date, datetime, timezone

import pytest
import requests
from conftest import DETAIL_REF, FakeHttp

from jobmarket.config import Company
from jobmarket.sources import SOURCES


def collect(name, config, http=None):
    return list(SOURCES[name](http or FakeHttp(), config).collect())


def test_arbeitsagentur_filters_titles_and_fetches_details(config):
    records = collect("arbeitsagentur", config)
    # All queries return the same 3 fixture ads: 2 match the titles, duplicates are dropped.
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


class FakeFeed:
    """An Arbeitnow feed with one matching ad per page; a number in `ages` is its age in days."""

    def __init__(self, ages, error_page=None, status=429):
        self.ages, self.error_page, self.status, self.pages = ages, error_page, status, []

    def get_json(self, url, params=None, headers=None):
        page = params["page"]
        self.pages.append(page)
        if page == self.error_page:
            response = requests.Response()
            response.status_code = self.status
            raise requests.HTTPError(f"{self.status} Client Error", response=response)
        now = datetime.now(timezone.utc).timestamp()
        ad = {
            "slug": f"ad-{page}", "title": "Data Analyst", "location": "Berlin",
            "created_at": now - self.ages[page - 1] * 86400,
        }  # fmt: skip
        return {"data": [ad], "links": {"next": "more" if page < len(self.ages) else None}}


def read_feed(config, feed, **settings):
    arbeitnow = config.sources.arbeitnow.model_copy(update=settings)
    sources = config.sources.model_copy(update={"arbeitnow": arbeitnow})
    source = SOURCES["arbeitnow"](feed, config.model_copy(update={"sources": sources}))
    return [r.source_id for r in source.collect()], source.incomplete


def test_arbeitnow_reads_the_whole_feed(config):
    ids, incomplete = read_feed(config, FakeFeed([0, 6, 2, 0]))  # the pages are not in order
    assert ids == ["ad-1", "ad-2", "ad-3", "ad-4"] and incomplete is None


def test_arbeitnow_stops_at_a_page_of_old_ads(config):
    feed = FakeFeed([0, 30, 30, 30])
    _, incomplete = read_feed(config, feed)
    assert feed.pages == [1, 2] and incomplete is None


def test_arbeitnow_says_when_the_page_limit_cut_it_short(config):
    ids, incomplete = read_feed(config, FakeFeed([0, 0, 0]), max_pages=2)
    assert ids == ["ad-1", "ad-2"] and "max_pages (2)" in incomplete
    assert read_feed(config, FakeFeed([0, 0]), max_pages=2)[1] is None  # exactly the whole feed


def test_arbeitnow_keeps_its_ads_when_the_feed_says_too_many_requests(config):
    ids, incomplete = read_feed(config, FakeFeed([0, 0, 0, 0], error_page=3))
    assert ids == ["ad-1", "ad-2"] and "too many requests at page 3" in incomplete


@pytest.mark.parametrize(("page", "status"), [(1, 429), (3, 500)])
def test_arbeitnow_other_errors_are_not_hidden(config, page, status):
    with pytest.raises(requests.HTTPError):
        read_feed(config, FakeFeed([0, 0, 0, 0], error_page=page, status=status))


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


def test_lever_keeps_matching_german_jobs_and_joins_the_lists(config):
    records = collect("lever", config)
    assert [r.payload["text"] for r in records] == ["Data Analyst (m/f/d) "]
    job = SOURCES["lever"].parse(records[0])
    assert (job.title, job.company, job.location) == ("Data Analyst (m/f/d)", "Example", "Remote")
    assert job.url.startswith("https://jobs.eu.lever.co/example/")
    assert job.posted_at == date(2026, 7, 27) and job.remote
    assert (job.salary_min, job.salary_max) == (52500, 60000)
    assert (job.salary_currency, job.salary_period) == ("EUR", "year")
    for part in ("Help us understand", "Your profile", "- SQL & dbt", "Questions?"):
        assert part in job.description


def test_lever_skips_a_board_on_neither_site(config, caplog):
    source = SOURCES["lever"](FakeHttp(), config)
    source.companies = lambda: [Company(name="Gone", ats="lever", slug="gone")]
    assert list(source.collect()) == []
    assert [call.split("/v0")[0] for call in source.http.calls] == [
        "https://api.lever.co", "https://api.eu.lever.co",
    ]  # fmt: skip
    assert "skipping gone" in caplog.text


def test_lever_does_not_try_the_other_site_after_other_errors(config):
    source = SOURCES["lever"](FakeHttp(fail={"lever.co"}), config)
    assert list(source.collect()) == []
    assert len(source.http.calls) == 1


def test_personio_joins_description_sections(config):
    records = collect("personio", config)
    assert [r.source_id for r in records] == ["1834171"]
    job = SOURCES["personio"].parse(records[0])
    assert job.location == "Munich, Berlin"
    assert job.url == "https://personio.jobs.personio.de/job/1834171"
    assert "- Own the data platform" in job.description
    assert "7+ years with Python & SQL." in job.description
    assert job.employment_type == "permanent, full-time"


def test_personio_reads_the_german_feed_for_ads_without_english_text(config):
    def ad(job_id, title, text):
        body = f"<jobDescription><name>Profil</name><value>{text}</value></jobDescription>"
        return (
            f"<position><id>{job_id}</id><office>Stuttgart</office><name>{title}</name>"
            f"<jobDescriptions>{body if text else ''}</jobDescriptions></position>"
        )

    feeds = {
        "en": ad(1, "Data Engineer (m/f/d)", "SQL") + ad(2, "Data Analyst", "") + ad(3, "BI", ""),
        "de": ad(1, "Data Engineer (m/w/d)", "SQL auf Deutsch")
        + ad(2, "Datenanalyst (m/w/d)", "Power BI")
        + ad(3, "BI", ""),
    }
    asked = []

    class Feeds:
        def get_text(self, url, params=None, headers=None):
            asked.append(params["language"])
            return f"<positions>{feeds[params['language']]}</positions>"

    records = collect("personio", config, Feeds())
    jobs = [SOURCES["personio"].parse(r) for r in records]
    assert [j.title for j in jobs] == ["Data Engineer (m/f/d)", "Datenanalyst (m/w/d)", "BI"]
    assert "SQL" in jobs[0].description and "Deutsch" not in jobs[0].description
    assert "Power BI" in jobs[1].description
    assert asked == ["en", "de"]  # the German feed is read once per company
