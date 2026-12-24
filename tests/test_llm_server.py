"""End to end through the real `openai` client, against a tiny local server that behaves like an
OpenAI-compatible API (as OpenRouter, Ollama or vLLM do). Checks what actually goes over HTTP."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import FakeHttp

from jobmarket.cli import main
from jobmarket.extract import ExtractionStopped, run_extract
from jobmarket.pipeline import collect, load
from jobmarket.store import Store

pytest.importorskip("openai")


class FakeApi(BaseHTTPRequestHandler):
    requests: list[dict] = []
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeApi.requests.append({"path": self.path, "auth": self.headers.get("Authorization"),
                                 "body": body})  # fmt: skip
        if FakeApi.status != 200:
            self.send_response(FakeApi.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "nope"}}')
            return
        answer = {
            name: None for name in body["response_format"]["json_schema"]["schema"]["required"]
        }
        answer |= {"must_have_skills": [["Python"], ["dbt"]], "role": "analytics_engineer"}
        reply = {
            "id": "x", "object": "chat.completion", "created": 0, "model": "served-model-1",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(answer)}}],
        }  # fmt: skip
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep test output quiet
        pass


@pytest.fixture
def server():
    FakeApi.requests, FakeApi.status = [], 200
    httpd = HTTPServer(("127.0.0.1", 0), FakeApi)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


@pytest.fixture
def custom_llm(config, server, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    return config.llm.model_copy(update={"provider": "custom", "base_url": server})


def test_real_client_sends_schema_and_stores_answers(config, custom_llm):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        counts = run_extract(store, custom_llm)
        served = store.con.execute(
            "SELECT DISTINCT role, model_served FROM job_fields WHERE role IS NOT NULL"
        ).fetchall()
    assert counts.new == 7 and counts.failed == 0
    assert served == [("analytics_engineer", "served-model-1")]
    first = FakeApi.requests[0]
    assert first["path"] == "/v1/chat/completions"
    assert first["auth"] == "Bearer test-key"
    assert first["body"]["response_format"]["type"] == "json_schema"
    assert "extra_body" not in first["body"] and "provider" not in first["body"]  # not OpenRouter


def test_wrong_key_stops_with_a_clear_message(config, custom_llm):
    FakeApi.status = 401
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        with pytest.raises(ExtractionStopped, match="LLM_API_KEY was rejected"):
            run_extract(store, custom_llm)


def test_command_line_extract_and_skills(config, custom_llm, tmp_path, capsys):
    settings = config.model_copy(update={"llm": custom_llm})
    path = tmp_path / "settings.yaml"
    path.write_text(json.dumps(settings.model_dump(mode="json")), encoding="utf-8")  # JSON is YAML
    collect(settings, FakeHttp())

    assert main(["--config", str(path), "load"]) == 0
    assert main(["--config", str(path), "extract", "--dry-run"]) == 0
    assert "7 LLM calls would be made" in capsys.readouterr().out
    assert main(["--config", str(path), "extract"]) == 0
    out = capsys.readouterr().out
    assert "7 newly extracted" in out and "skills dropped because their ad" in out
    assert main(["--config", str(path), "extract"]) == 0
    assert "7 from cache, 0 newly extracted" in capsys.readouterr().out
    assert main(["--config", str(path), "skills"]) == 0
    out = capsys.readouterr().out
    assert "dbt" in out and "Python" in out
