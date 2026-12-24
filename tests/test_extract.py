"""The extraction run with a fake LLM client: caching, limits, errors, skills. No network."""

import json
from datetime import datetime
from types import SimpleNamespace

import openai
import pytest
from conftest import FakeHttp

from jobmarket.extract import ExtractionStopped, parse_json, run_extract
from jobmarket.models import Job
from jobmarket.pipeline import collect, load
from jobmarket.store import Store

try:  # newer openai versions are built on httpx2, older ones on httpx
    import httpx2 as httpx
except ImportError:
    import httpx

ANSWER = {
    "must_have_skills": [["python"], ["PySpark", "Kafka"]],
    "nice_to_have_skills": ["SQL"],
    "ad_language": "english",
    "role": "Data Engineer",
    "seniority": "senior",
    "years_experience_min": 3,
    "german_level": "good",
    "english_level": "fluent",
    "remote_policy": "hybrid",
    "contract_type": "permanent",
    "salary_min_eur_year": None,
    "salary_max_eur_year": None,
    "visa_sponsorship": None,
}


class FakeClient:
    """Behaves like openai.OpenAI() for chat.completions.create; records every request."""

    def __init__(self, answer=ANSWER, error=None, model="provider/model-v1"):
        self.requests = []
        self.answer, self.error, self.model = answer, error, model
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        answer = self.answer(request) if callable(self.answer) else self.answer
        content = answer if isinstance(answer, str) else json.dumps(answer)
        message = SimpleNamespace(content=content)
        return SimpleNamespace(model=self.model, choices=[SimpleNamespace(message=message)])


def status_error(code: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://example.org/v1/chat/completions")
    response = httpx.Response(code, request=request)
    return openai.APIStatusError(f"HTTP {code}", response=response, body=None)


@pytest.fixture
def store(config):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        yield store


def rows(store):
    return store.con.execute(
        "SELECT uid, role, seniority, skills, model_served FROM job_fields WHERE role IS NOT NULL"
    ).fetchall()


def test_first_run_calls_the_model_and_second_run_uses_the_cache(store, config):
    client = FakeClient()
    first = run_extract(store, config.llm, client=client)
    assert (first.jobs, first.new, first.from_cache, first.failed) == (7, 7, 0, 0)
    assert len(client.requests) == 7

    again = run_extract(store, config.llm, client=FakeClient(error=AssertionError("no calls!")))
    assert (again.new, again.from_cache) == (0, 7)  # the gate: a re-run makes 0 LLM calls

    uid, role, seniority, skills, served = rows(store)[0]
    assert (role, seniority, served) == ("data_engineer", "senior", "provider/model-v1")


ENGLISH_AD = """You will work with Kafka.
You have: Python, SQL, machine learning and experience with AWS, Azure or Google Cloud.
Postgres or PostgreSQL. Nice to have: dbt, Python 3."""

GERMAN_AD = """Dein Profil: sehr gute Python- und SQL-Kenntnisse, Erfahrung mit maschinellem Lernen
und mit Vektordatenbanken. Idealerweise kennst du Power BI oder Tableau."""


@pytest.fixture
def two_ads(config):
    """An English and a German ad, and a client that answers each with its own skills."""
    now = datetime(2026, 12, 22)
    ads = [("en", "Data Engineer", ENGLISH_AD), ("de", "Datenanalyst (m/w/d)", GERMAN_AD)]
    jobs = [Job(source="test", source_id=i, title=t, company=i, description=d) for i, t, d in ads]
    answers = {
        "Data Engineer": {
            "must_have_skills": [
                ["Python"], ["SQL"], ["AWS", "Azure", "Google Cloud"], ["Postgres", "PostgreSQL"],
                ["machine learning"], ["Java"], ["python"],
            ],
            "nice_to_have_skills": ["dbt", "Python 3", "Terraform"],
            "ad_language": "english",
            "role": "analytics_engineer",
        },
        "Datenanalyst (m/w/d)": {
            "must_have_skills": [
                ["Python"], ["SQL"], ["maschinellem Lernen"], ["Vektordatenbanken"],
            ],
            "nice_to_have_skills": ["Power BI", "Tableau"],
            "ad_language": "german",
            "role": "data_analyst",
        },
    }  # fmt: skip

    def answer(request):
        title = request["messages"][1]["content"].splitlines()[0].removeprefix("Job title: ")
        return ANSWER | answers[title]

    with Store(config.storage.database) as store:
        store.save_jobs(jobs, "run-1", now)
        yield store, FakeClient(answer)


def facts(store, source_id):
    row = store.con.execute(
        "SELECT must_have_skills, nice_to_have_skills, skills, ad_language, target_role "
        "FROM job_fields WHERE source_id = ?",
        [source_id],
    ).fetchone()
    return [json.loads(value) for value in row[:3]] + list(row[3:])


def test_must_haves_are_groups_of_canonical_skills(two_ads, config):
    store, client = two_ads
    run_extract(store, config.llm, client=client)
    must_have, nice, everything, language, target = facts(store, "en")
    # Two spellings in one group are one skill, a repeated requirement counts once, and
    # "Java" is not in the ad.
    assert must_have == [
        ["Python"], ["SQL"], ["AWS", "Azure", "GCP"], ["PostgreSQL"], ["Machine learning"],
    ]  # fmt: skip
    assert nice == ["dbt"]  # Python is already a must-have, "Terraform" is not in the ad
    assert everything == [
        "Python", "SQL", "AWS", "Azure", "GCP", "PostgreSQL", "Machine learning", "dbt",
    ]  # fmt: skip
    assert (language, target) == ("english", "data_engineer")


def test_a_german_ad_gives_the_same_skill_names(two_ads, config):
    store, client = two_ads
    run_extract(store, config.llm, client=client)
    must_have, nice, _, language, target = facts(store, "de")
    assert must_have == [["Python"], ["SQL"], ["Machine learning"], ["Vector databases"]]
    assert nice == ["Power BI", "Tableau"]
    assert (language, target) == ("german", "data_analyst")


def test_the_run_counts_skills_that_are_not_in_the_ad(two_ads, config):
    store, client = two_ads
    assert run_extract(store, config.llm, client=client).dropped == {"Java": 1, "Terraform": 1}
    again = run_extract(store, config.llm, client=FakeClient(error=AssertionError("no calls!")))
    assert again.from_cache == 2 and again.dropped.total() == 2  # the same from the cache


def test_the_flat_skill_list_still_works_on_its_own(two_ads, config):
    store, _ = two_ads
    llm = config.llm.model_copy(update={"fields": ["technical_skills", "role"]})
    run_extract(store, llm, client=FakeClient({"technical_skills": ["python"], "role": "other"}))
    row = store.con.execute(
        "SELECT DISTINCT skills, must_have_skills, target_role FROM job_fields"
    ).fetchall()
    assert row == [('["Python"]', None, None)]


def test_request_has_prompt_schema_and_title(store, config):
    client = FakeClient()
    run_extract(store, config.llm, limit=1, client=client)
    request = client.requests[0]
    assert request["model"] == config.llm.model and request["temperature"] == 0
    assert "- role (one of: data_engineer," in request["messages"][0]["content"]
    assert request["messages"][1]["content"].startswith("Job title: ")
    schema = request["response_format"]["json_schema"]
    assert schema["strict"] is True and "role" in schema["schema"]["required"]
    assert request["extra_body"] == {"provider": {"require_parameters": True}}  # OpenRouter only


def test_rebuilding_the_database_restores_fields_from_the_cache(store, config):
    run_extract(store, config.llm, client=FakeClient())
    store.con.execute("DELETE FROM extractions")
    restored = run_extract(store, config.llm, client=FakeClient(error=AssertionError("no!")))
    assert restored.from_cache == 7 and len(rows(store)) == 7


def test_changing_the_model_or_fields_makes_new_requests(store, config):
    run_extract(store, config.llm, client=FakeClient())
    other_model = config.llm.model_copy(update={"model": "another/model"})
    assert run_extract(store, other_model, client=FakeClient()).new == 7
    fewer_fields = config.llm.model_copy(update={"fields": ["role"]})
    assert run_extract(store, fewer_fields, client=FakeClient({"role": "ml_engineer"})).new == 7


def test_limit_and_dry_run_control_cost(store, config):
    dry = run_extract(store, config.llm, dry_run=True, client=FakeClient(error=AssertionError()))
    assert (dry.new, dry.not_done) == (0, 7)
    limited = run_extract(store, config.llm, limit=2, client=FakeClient())
    assert (limited.new, limited.not_done) == (2, 5)


def test_bad_answers_are_counted_and_retried_next_time(store, config):
    bad = run_extract(store, config.llm, client=FakeClient(answer="Sorry, I cannot help."))
    assert (bad.new, bad.failed) == (0, 7)
    good = run_extract(store, config.llm, client=FakeClient())
    assert good.new == 7  # failures were not cached


def test_timeouts_skip_one_job_but_auth_and_rate_limits_stop_the_run(store, config):
    timeout = openai.APITimeoutError(request=httpx.Request("POST", "https://example.org"))
    assert run_extract(store, config.llm, client=FakeClient(error=timeout)).failed == 7
    with pytest.raises(ExtractionStopped, match="rejected"):
        run_extract(store, config.llm, client=FakeClient(error=status_error(401)))
    with pytest.raises(ExtractionStopped, match="Rate limit"):
        run_extract(store, config.llm, client=FakeClient(error=status_error(429)))


def test_parse_json_tolerates_fences_and_text():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Here: {"a": 1} done') == {"a": 1}
    assert parse_json("no json") is None
