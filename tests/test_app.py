"""The dashboard renders without errors on a small fixture database."""

from pathlib import Path

import pytest
from conftest import FakeHttp
from test_extract import FakeClient

from jobmarket.extract import run_extract
from jobmarket.pipeline import collect, load
from jobmarket.store import Store

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parent.parent / "src" / "jobmarket" / "app.py"


def test_dashboard_renders(config, monkeypatch):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
    monkeypatch.setenv("JOBMARKET_DB", str(config.storage.database))

    app = AppTest.from_file(str(APP), default_timeout=30).run()

    assert not app.exception
    assert app.metric[0].value == "7"
    assert "jobmarket extract" in app.info[0].value  # no fields extracted yet


def test_dashboard_shows_extracted_fields(config, monkeypatch):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        run_extract(store, config.llm, client=FakeClient())
    monkeypatch.setenv("JOBMARKET_DB", str(config.storage.database))

    app = AppTest.from_file(str(APP), default_timeout=30).run()

    assert not app.exception
    assert app.metric[3].value == "7"  # jobs with extracted fields
    assert not app.info  # charts instead of the "run extract" hint


def test_dashboard_explains_missing_database(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBMARKET_DB", str(tmp_path / "missing.duckdb"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert "jobmarket collect" in app.info[0].value
