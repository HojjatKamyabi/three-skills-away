"""LLM extraction with a fake client: no API key or network needed."""

import json
from types import SimpleNamespace

from conftest import FakeHttp

from jobmarket.extract import normalise_result, parse_response, run_extract
from jobmarket.pipeline import collect, load
from jobmarket.store import Store


class FakeClient:
    """Mimics openai.OpenAI().chat.completions.create and returns a fixed answer."""

    def __init__(self, content):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.content = content

    def create(self, **kwargs):
        self.calls += 1
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(model="served/model-1", choices=[SimpleNamespace(message=message)])


def test_parse_response_tolerates_fences_and_text():
    assert parse_response('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_response('Here: {"a": 1} done') == {"a": 1}
    assert parse_response("no json") is None


def test_normalise_result_cleans_skills_and_seniority():
    result = normalise_result(
        {"required_skills": ["Python", " python ", "SQL", ""], "seniority_level": "senior"}
    )
    assert result == {"required_skills": ["Python", "SQL"], "seniority_level": "Senior"}
    assert normalise_result({"required_skills": "A, B", "seniority_level": "guru"}) == {
        "required_skills": ["A", "B"], "seniority_level": "Unknown",
    }  # fmt: skip


def test_run_extract_saves_results_once(config):
    collect(config, FakeHttp())
    answer = json.dumps({"required_skills": ["Python", "SQL"], "seniority_level": "Mid"})
    client = FakeClient(answer)
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        assert run_extract(store, config.llm, client=client) == {"done": 6, "failed": 0}
        assert run_extract(store, config.llm, client=client) == {"done": 0, "failed": 0}
        served = store.con.execute(
            "SELECT DISTINCT model_served FROM extractions WHERE model_served IS NOT NULL"
        ).fetchall()
    assert client.calls == 5  # one ad has no description: stored as "Unknown" without a call
    assert served == [("served/model-1",)]
