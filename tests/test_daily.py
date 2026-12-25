"""The daily job (deploy/daily.py) against a local folder in place of the Azure container."""

import itertools
import json
import logging
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import daily
import fake_az
import pytest
import yaml
from conftest import REPO, FakeHttp

from jobmarket.pipeline import collect
from jobmarket.raw import run_dirs
from jobmarket.sources import SOURCES
from jobmarket.store import Store

REAL_RUN = subprocess.run


def run_in_process(command, **options) -> subprocess.CompletedProcess:
    """Call the stand-in without starting a program each time, which is slow on Windows."""
    try:
        out = fake_az.main(command[len(daily.AZ) :])
    except SystemExit as err:
        return subprocess.CompletedProcess(command, 1, "", str(err))
    return subprocess.CompletedProcess(command, 0, out, "")


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Runs are named after their start: here every look at the clock is an hour later."""
    hours = itertools.count()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(hours=next(hours))

    monkeypatch.setattr("jobmarket.pipeline.datetime", Clock)
    yield
    logging.disable(logging.NOTSET)  # the script turns the package's log off


class Cloud:
    """The container's folder, and what was asked of it."""

    def __init__(self, folder: Path, log: Path):
        self.folder = folder
        self.log = log

    def files(self) -> dict[str, bytes]:
        found = (p for p in self.folder.rglob("*") if p.is_file())
        return {p.relative_to(self.folder).as_posix(): p.read_bytes() for p in found}

    def calls(self, command: str) -> list[str]:
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return [name for kind, name in map(json.loads, lines) if kind == command]

    def runs(self) -> set[str]:
        return daily.finished_runs(set(self.files()))

    def database_runs(self) -> set[str] | None:
        return daily.loaded_runs(self.folder / "jobs.duckdb")


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    folder = tmp_path / "container"
    folder.mkdir()
    monkeypatch.setattr(daily, "AZ", [sys.executable, str(REPO / "tests" / "fake_az.py")])
    monkeypatch.setattr(subprocess, "run", run_in_process)
    monkeypatch.setenv("FAKE_AZ_FOLDER", str(folder))
    monkeypatch.setenv("FAKE_AZ_LOG", str(tmp_path / "az.log"))
    monkeypatch.setenv("JOBS_ACCOUNT", "account")
    monkeypatch.setenv("JOBS_CONTAINER", "jobs")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return Cloud(folder, tmp_path / "az.log")


@pytest.fixture
def computer(config, tmp_path):
    """A function that gives the settings of a new, empty computer, as every GitHub run has."""

    def new(name: str):
        data = tmp_path / name
        storage = {"raw_dir": data / "raw", "database": data / "jobs.duckdb"}
        return config.model_copy(
            update={
                "storage": config.storage.model_copy(update=storage),
                "llm": config.llm.model_copy(update={"cache_dir": data / "llm_cache"}),
            }
        )

    return new


def step(monkeypatch, config, name: str) -> int:
    monkeypatch.setattr(daily, "load_config", lambda: config)
    return daily.main([name])


@pytest.fixture
def day(monkeypatch):
    """A function that runs the steps of one day like the workflow: it stops at a failed step,
    but still checks. Returns the exit codes by step."""

    def run(config, http=None, break_at=0) -> dict[str, int]:
        monkeypatch.setitem(
            daily.STEPS, "collect", lambda c: daily.collect_step(c, http or FakeHttp())
        )
        monkeypatch.setenv("FAKE_AZ_BREAK_AT", str(break_at))
        codes = {}
        for name in ("collect", "pull", "load", "push"):
            codes[name] = step(monkeypatch, config, name)
            if codes[name]:
                break
        codes["check"] = step(monkeypatch, config, "check")
        return codes

    return run


OK = dict.fromkeys(["collect", "pull", "load", "push", "check"], 0)


@pytest.mark.parametrize("run", [run_in_process, REAL_RUN])
def test_the_first_day_fills_an_empty_container(cloud, computer, day, monkeypatch, run):
    monkeypatch.setattr(subprocess, "run", run)
    assert day(computer("monday")) == OK
    (run,) = cloud.runs()
    assert set(cloud.files()) == {
        "jobs.duckdb", f"raw/{run}/run.json", *(f"raw/{run}/{s}.jsonl" for s in SOURCES),
    }  # fmt: skip
    assert cloud.calls("upload")[-2:] == [f"raw/{run}/run.json", "jobs.duckdb"]
    assert cloud.database_runs() == {run}


def test_the_next_day_loads_only_the_new_run(cloud, computer, day, capsys):
    day(computer("monday"))
    before, tuesday = cloud.files(), computer("tuesday")
    capsys.readouterr()
    assert day(tuesday) == OK
    assert len(run_dirs(tuesday.storage.raw_dir)) == 1  # Monday's raw files stayed on Azure
    out = capsys.readouterr().out
    assert "Pulled 0 runs" in out and "Loaded 1 run with 7 ads" in out
    assert len(cloud.runs()) == 2 and cloud.database_runs() == cloud.runs()
    # Nothing that was there has changed, except the database.
    after = cloud.files()
    assert {n: after[n] for n in before if n != "jobs.duckdb"} == {
        n: content for n, content in before.items() if n != "jobs.duckdb"
    }


@pytest.mark.parametrize("break_at", [1, 4, 7, 8])  # 6 sources, then run.json, then the database
def test_an_interrupted_run_leaves_the_container_usable(cloud, computer, day, break_at):
    day(computer("monday"))
    (monday,) = cloud.runs()
    uploads = len(cloud.calls("upload"))
    assert day(computer("tuesday"), break_at=uploads + break_at)["push"] == 1
    assert cloud.runs() >= {monday} and cloud.database_runs() == {monday}
    assert (len(cloud.runs()) == 2) is (break_at == 8)  # finished only once run.json is there

    assert day(computer("wednesday")) == OK
    assert cloud.database_runs() == cloud.runs()
    assert len(cloud.runs()) == (3 if break_at == 8 else 2)


def test_an_interrupted_push_can_be_repeated(cloud, computer, day, monkeypatch):
    config = computer("monday")
    day(config, break_at=4)
    assert cloud.runs() == set()
    monkeypatch.setenv("FAKE_AZ_BREAK_AT", "0")
    assert step(monkeypatch, config, "push") == 0
    assert len(cloud.runs()) == 1 and cloud.database_runs() == cloud.runs()


def test_runs_uploaded_by_hand_are_loaded_the_next_day(cloud, computer, day):
    day(computer("monday"))
    by_hand = computer("at-home")
    by_hand.storage.raw_dir.parent.mkdir()
    run = collect(by_hand, FakeHttp())
    run.rename(cloud.folder / "raw" / run.name)
    assert day(computer("tuesday")) == OK
    assert len(cloud.runs()) == 3 and cloud.database_runs() == cloud.runs()


@pytest.mark.parametrize("damage", ["older version", "broken file", "missing"])
def test_an_unusable_database_is_made_again_from_every_run(cloud, computer, day, damage):
    day(computer("monday"))
    day(computer("tuesday"))
    database = cloud.folder / "jobs.duckdb"
    if damage == "older version":
        with Store(database) as store:
            store.con.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    elif damage == "broken file":
        database.write_bytes(b"not a database" * 1000)
    else:
        database.unlink()
    assert day(computer("wednesday")) == OK
    assert len(cloud.runs()) == 3 and cloud.database_runs() == cloud.runs()


def test_a_database_that_lacks_runs_does_not_replace_the_better_one(
    cloud, computer, day, monkeypatch, capsys
):
    day(computer("monday"))
    before = cloud.files()["jobs.duckdb"]
    home = computer("at-home")
    collect(home, FakeHttp())
    assert step(monkeypatch, home, "load") == step(monkeypatch, home, "push") == 0
    assert "Kept the container's database: the one here lacks 1 run." in capsys.readouterr().out
    assert cloud.files()["jobs.duckdb"] == before and len(cloud.runs()) == 2


def test_ai_answers_are_kept_on_both_sides(cloud, computer, day, monkeypatch):
    def answers(folder: Path) -> list[str]:
        text = (folder / "llm_cache" / "m.jsonl").read_text(encoding="utf-8")
        return [json.loads(line)["key"] for line in text.split("\n") if line]

    def add(folder: Path, *keys: str) -> None:
        (folder / "llm_cache").mkdir(parents=True, exist_ok=True)
        with open(folder / "llm_cache" / "m.jsonl", "a", encoding="utf-8", newline="\n") as file:
            file.writelines(json.dumps({"key": k, "raw": "a\u2028b"}) + "\n" for k in keys)

    add(cloud.folder, "a", "b")
    config = computer("monday")
    add(config.storage.database.parent, "b", "c")
    assert step(monkeypatch, config, "pull") == 0
    assert answers(config.storage.database.parent) == ["b", "c", "a"]
    add(cloud.folder, "d")  # someone else added an answer in the meantime
    assert step(monkeypatch, config, "push") == 0
    assert answers(cloud.folder) == ["a", "b", "d", "c"]
    uploads = cloud.calls("upload")
    assert step(monkeypatch, config, "push") == 0
    assert cloud.calls("upload") == uploads  # nothing new, so nothing is written


def test_no_text_of_an_ad_reaches_the_log(cloud, computer, day, monkeypatch, tmp_path, capfd):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    config = computer("monday")
    day(config)
    log = "".join(capfd.readouterr()) + (tmp_path / "summary.md").read_text(encoding="utf-8")
    with Store(config.storage.database) as store:
        jobs = store.con.execute("SELECT title, company, source_id, description FROM jobs")
        texts = {t for job in jobs.fetchall() for value in job if value for t in value.split("\n")}
    assert len(texts) > 20
    assert [t for t in texts if len(t.strip()) > 3 and t in log] == []
    assert "| greenhouse | 1 | 1 | ok, incomplete, see run.json |" in log  # one closed board


SECRET = "We offer 30 days of holiday"


@pytest.mark.parametrize(
    ("change", "result"),
    [
        ("error", "| arbeitnow | 1 | 1 | FAILED: ValueError |"),
        ("nothing", "| arbeitnow | 0 | 0 | FAILED: no ads |"),
        ("unreadable", "| arbeitnow | 1 | 0 | FAILED: no ad could be read |"),
    ],
)
def test_a_source_without_ads_fails_the_run_after_storing_the_rest(
    cloud, computer, day, monkeypatch, capfd, caplog, change, result
):
    def fake_collect(self):
        if change != "nothing":
            title = {} if change == "unreadable" else {"title": "Data Engineer"}
            yield self.record("1", None, {"description": SECRET, **title})
        if change == "error":
            raise ValueError(SECRET)

    monkeypatch.setattr("jobmarket.sources.arbeitnow.Arbeitnow.collect", fake_collect)
    assert day(computer("monday")) == OK | {"check": 1}
    log = "".join(capfd.readouterr())
    assert result in log and SECRET not in log
    assert caplog.records == []  # the package's log names the error with its message
    assert len(cloud.runs()) == 1 and cloud.database_runs() == cloud.runs()


def test_a_few_unreadable_ads_are_counted_but_do_not_fail_the_run(
    cloud, computer, day, monkeypatch, capfd
):
    def fake_collect(self):
        yield self.record("1", None, {"title": "Data Engineer"})
        yield self.record("2", None, {"description": SECRET})

    monkeypatch.setattr("jobmarket.sources.arbeitnow.Arbeitnow.collect", fake_collect)
    assert day(computer("monday")) == OK
    log = "".join(capfd.readouterr())
    assert "| arbeitnow | 2 | 1 | ok, 1 ad could not be read |" in log and SECRET not in log


def test_a_crash_says_where_but_not_what(cloud, computer, monkeypatch, capfd):
    def crash(*args):
        raise ValueError(SECRET)

    monkeypatch.setattr(daily, "load", crash)
    assert step(monkeypatch, computer("monday"), "load") == 1
    log = "".join(capfd.readouterr())
    assert re.search(r"load failed: ValueError at .*daily\.py:\d+", log) and SECRET not in log


def test_the_check_works_without_the_storage(cloud, computer, day, monkeypatch, capfd):
    monkeypatch.setenv("JOBS_CONTAINER", "not-there")
    assert day(computer("monday")) == {"collect": 0, "pull": 1, "check": 0}
    out, err = capfd.readouterr()
    assert "| lever | 1 | ? | ok |" in out and "ContainerNotFound" in err


def test_missing_settings_and_a_missing_cli_are_explained(computer, cloud, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    monkeypatch.setattr(daily, "AZ", ["no-such-program"])
    assert step(monkeypatch, computer("monday"), "pull") == 1
    assert "Azure CLI (az) is not installed" in capsys.readouterr().err
    monkeypatch.delenv("JOBS_ACCOUNT")
    assert step(monkeypatch, computer("monday"), "pull") == 1
    assert "Set JOBS_ACCOUNT" in capsys.readouterr().err
    assert daily.main(["all"]) == 2


def test_the_workflow_publishes_nothing_and_runs_every_step():
    text = (REPO / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["collect"]["steps"]
    actions = [s["uses"] for s in steps if "uses" in s]
    assert all(re.fullmatch(r"[\w/-]+@[0-9a-f]{40}", action) for action in actions)
    assert {a.split("@")[0] for a in actions} == {
        "actions/checkout", "astral-sh/setup-uv", "azure/login",
    }  # no artifact, no cache  # fmt: skip
    commands = [s["run"].split("daily.py ")[1] for s in steps if "daily.py" in s.get("run", "")]
    assert commands == list(daily.STEPS)
