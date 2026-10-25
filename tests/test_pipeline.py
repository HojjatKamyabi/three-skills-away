"""End to end on fixtures: collect -> raw files -> database, and the Phase 2 gate checks."""

import json
from datetime import datetime

import pytest
from conftest import FakeHttp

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
        "personio.jsonl", "run.json",
    ]  # fmt: skip
    manifest = read_manifest(run_dir)
    assert manifest["run_id"] == run_dir.name
    assert manifest["sources"]["arbeitsagentur"] == {"records": 2, "error": None}
    assert manifest["config"]["search"]["max_age_days"] == 7  # settings saved with the run


def test_one_failing_source_does_not_stop_the_others(config):
    run_dir = collect(config, FakeHttp(fail={"arbeitnow.com"}))
    sources = read_manifest(run_dir)["sources"]
    assert "simulated failure" in sources["arbeitnow"]["error"]
    assert sources["greenhouse"]["records"] == 1


def test_load_is_idempotent_and_tracks_first_and_last_seen(config):
    first = collect(config, FakeHttp())
    second = collect(config, FakeHttp())
    with Store(config.storage.database) as store:
        assert load(store, config.storage.raw_dir) == {first.name: 6, second.name: 6}
        assert load(store, config.storage.raw_dir) == {}  # nothing new: no duplicates
        rows = job_rows(store)
        assert len(rows) == 6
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
    assert (total, unique, postings) == (7, 6, 2)


def test_old_database_schema_asks_for_rebuild(config):
    with Store(config.storage.database) as store:
        store.con.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    with pytest.raises(SchemaMismatch, match="rebuild"):
        Store(config.storage.database)


def test_run_folders_are_listed_oldest_first(config, tmp_path):
    for name in ["20261012T100000Z", "20261001T100000Z"]:
        (config.storage.raw_dir / name).mkdir(parents=True)
        (config.storage.raw_dir / name / "run.json").write_text(
            json.dumps({"run_id": name, "started_at": datetime.now().isoformat()})
        )
    assert [p.name for p in run_dirs(config.storage.raw_dir)] == [
        "20261001T100000Z", "20261012T100000Z",
    ]  # fmt: skip
