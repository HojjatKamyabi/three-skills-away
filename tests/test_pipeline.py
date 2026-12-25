"""End to end on fixtures: collect -> raw files -> database, and the Phase 2 gate checks."""

import json
from datetime import datetime

import pytest
from conftest import FakeHttp

from jobmarket.cli import open_store, print_run
from jobmarket.pipeline import collect, load
from jobmarket.raw import read_manifest, run_dirs
from jobmarket.store import SchemaMismatch, Store


def job_rows(store):
    return store.con.execute(
        "SELECT uid, first_seen, last_seen, first_run, last_run FROM jobs ORDER BY uid"
    ).fetchall()


def test_collect_writes_one_run_folder(config):
    run_dir = collect(config, FakeHttp())
    files = sorted(p.name for p in run_dir.iterdir())
    assert files == [
        "arbeitnow.jsonl", "arbeitsagentur.jsonl", "ashby.jsonl", "greenhouse.jsonl",
        "lever.jsonl", "personio.jsonl", "run.json",
    ]  # fmt: skip
    manifest = read_manifest(run_dir)
    assert manifest["run_id"] == run_dir.name
    assert manifest["sources"]["arbeitsagentur"] == {
        "records": 2, "error": None, "incomplete": None,
    }  # fmt: skip
    assert manifest["config"]["search"]["max_age_days"] == 7  # settings saved with the run


def test_one_failing_source_does_not_stop_the_others(config):
    run_dir = collect(config, FakeHttp(fail={"arbeitnow.com"}))
    sources = read_manifest(run_dir)["sources"]
    assert "simulated failure" in sources["arbeitnow"]["error"]
    assert sources["greenhouse"]["records"] == 1


def test_a_source_that_fails_halfway_keeps_what_it_returned(config, monkeypatch):
    def collect_then_fail(self):
        yield self.record("1", None, {"title": "Data Engineer"})
        raise ConnectionError("simulated break")

    monkeypatch.setattr("jobmarket.sources.arbeitnow.Arbeitnow.collect", collect_then_fail)
    result = read_manifest(collect(config, FakeHttp()))["sources"]["arbeitnow"]
    assert result["records"] == 1 and "simulated break" in result["error"]


@pytest.mark.parametrize(("limit", "cut_short"), [(1, True), (2, False)])
def test_a_source_that_reaches_the_job_limit_says_so(config, limit, cut_short, capsys):
    search = config.search.model_copy(update={"max_jobs_per_source": limit})
    run_dir = collect(config.model_copy(update={"search": search}), FakeHttp())
    result = read_manifest(run_dir)["sources"]["arbeitsagentur"]  # the fixture has 2 matching ads
    assert result["records"] == limit and result["error"] is None
    assert (result["incomplete"] is not None) is cut_short

    print_run(read_manifest(run_dir))
    assert (f"INCOMPLETE: stopped at max_jobs_per_source ({limit})" in capsys.readouterr().out) is (
        cut_short
    )


def test_load_is_idempotent_and_tracks_first_and_last_seen(config):
    first = collect(config, FakeHttp())
    second = collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        assert load(store, config.storage.raw_dir) == {first.name: 7, second.name: 7}
        assert load(store, config.storage.raw_dir) == {}  # nothing new: no duplicates
        rows = job_rows(store)
        assert len(rows) == 7
        assert all(r[3] == first.name and r[4] == second.name for r in rows)
        assert all(r[1] <= r[2] for r in rows)
        before = rows

        load(store, config.storage.raw_dir, rebuild=True)  # rebuild from raw files
        assert job_rows(store) == before


def test_personal_data_never_reaches_the_database(config):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        text = " ".join(r[0] for r in store.con.execute("SELECT description FROM jobs").fetchall())
    assert "jane.doe@example.com" not in text and "+49 30 1234567" not in text
    assert "[email removed]" in text


def test_same_job_on_two_sources_counts_once(config):
    run_dir = collect(config, FakeHttp())
    # Simulate the Celonis ad also appearing on Arbeitnow under another id.
    record = json.loads((run_dir / "greenhouse.jsonl").read_text(encoding="utf-8"))
    copy = {
        **record, "source": "arbeitnow", "source_id": "copy-1",
        "payload": {"slug": "copy-1", "title": "Senior Data Engineer (m/w/d)",
                    "company_name": "Celonis GmbH", "location": "Munich", "created_at": 1791468286},
    }  # fmt: skip
    with open(run_dir / "arbeitnow.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(copy) + "\n")

    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        total = store.con.execute("SELECT count(*) FROM jobs").fetchone()[0]
        unique = store.con.execute("SELECT count(*) FROM jobs_unique").fetchone()[0]
        postings = store.con.execute(
            "SELECT n_postings FROM jobs_unique WHERE dedupe_key LIKE '%celonis%'"
        ).fetchone()[0]
    assert (total, unique, postings) == (8, 7, 2)


def test_old_database_is_rebuilt_from_raw_files(config):
    collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        load(store, config.storage.raw_dir)
        store.con.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    with pytest.raises(SchemaMismatch, match="rebuild"):
        Store(config.storage.database)

    with open_store(config) as store:  # what every command uses: rebuilds automatically
        assert store.con.execute("SELECT count(*) FROM jobs").fetchone()[0] == 7


def test_run_folders_are_listed_oldest_first(config, tmp_path):
    for name in ["20261012T100000Z", "20261001T100000Z"]:
        (config.storage.raw_dir / name).mkdir(parents=True)
        (config.storage.raw_dir / name / "run.json").write_text(
            json.dumps({"run_id": name, "started_at": datetime.now().isoformat()})
        )
    assert [p.name for p in run_dirs(config.storage.raw_dir)] == [
        "20261001T100000Z", "20261012T100000Z",
    ]  # fmt: skip
