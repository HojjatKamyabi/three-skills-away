"""Daily collecting into private storage: the steps of .github/workflows/collect.yml.

    uv run python deploy/daily.py STEP

    collect   read every source into a new run folder (does not need Azure)
    pull      copy the database from the container, and the runs it does not hold yet
    load      load those runs and the new one into the database
    push      add what the container lacks; the database goes last
    check     print the counts per source; fail if a source failed or returned nothing

The container is laid out like the local data folder:

    raw/<run_id>/<source>.jsonl, run.json   only ever added, run.json last
    llm_cache/<model>.jsonl                 the AI's answers, lines are only ever added
    jobs.duckdb                             a cache, made again from the two above if need be

A run counts only once its run.json is there, so an interrupted run leaves nothing half-read:
the next one picks up every finished run the database lacks. Runs uploaded by hand arrive the
same way.

The repository is public, and so are its logs. So this script prints counts and names of sources
only, never an ad or the message of an error, which can quote one. The messages are in run.json,
in the container.

JOBS_ACCOUNT and JOBS_CONTAINER name the storage. The Azure CLI does the copying, so sign in
first (`az login`). Setup, cost and what to do when a run fails: deploy/README.md.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path

import duckdb

from jobmarket.cli import open_store
from jobmarket.config import Config, load_config
from jobmarket.pipeline import collect, load, parse_run
from jobmarket.raw import read_manifest, run_dirs
from jobmarket.store import SchemaMismatch, Store

AZ = [shutil.which("az") or "az"]  # on Windows this is az.cmd
RAW, ANSWERS, DATABASE = "raw/", "llm_cache/", "jobs.duckdb"


class StorageError(RuntimeError):
    """The storage could not be reached or is not set up. The message is safe to print."""


class Container:
    """A private blob container, read and written with the Azure CLI."""

    def __init__(self, account: str, name: str):
        self.account = account
        self.name = name

    def _az(self, *args: str) -> str:
        command = [*AZ, "storage", "blob", *args, "--account-name", self.account]
        command += ["--auth-mode", "login", "--only-show-errors"]
        try:
            done = subprocess.run(
                command, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL
            )
        except FileNotFoundError:
            raise StorageError("The Azure CLI (az) is not installed.") from None
        if done.returncode:
            raise StorageError(f"az storage blob {args[0]} failed:\n{done.stderr.strip()}")
        return done.stdout

    def names(self) -> set[str]:
        out = self._az("list", "--container-name", self.name, "--num-results", "*",
                       "--query", "[].name", "--output", "tsv")  # fmt: skip
        return set(out.split())

    def download(self, name: str, path: Path) -> None:
        self._az("download", "--container-name", self.name, "--name", name, "--file", str(path),
                 "--no-progress", "--output", "none")  # fmt: skip

    def download_all(self, prefix: str, folder: Path) -> None:
        """Copy everything under a prefix into a folder, keeping the full names."""
        self._az("download-batch", "--source", self.name, "--destination", str(folder),
                 "--pattern", f"{prefix}*", "--no-progress", "--output", "none")  # fmt: skip

    def upload(self, path: Path, name: str, overwrite: bool = False) -> None:
        """Azure shows a file only when all of it has arrived; until then the old one stays."""
        self._az("upload", "--container-name", self.name, "--name", name, "--file", str(path),
                 "--overwrite", str(overwrite).lower(),
                 "--no-progress", "--output", "none")  # fmt: skip


def count(number: int, thing: str) -> str:
    return f"{number} {thing}" + ("" if number == 1 else "s")


def finished_runs(names: set[str]) -> set[str]:
    """The runs in the container that have their run.json."""
    return {name.split("/")[1] for name in names if re.fullmatch(r"raw/[^/]+/run\.json", name)}


def loaded_runs(database: Path) -> set[str] | None:
    """The runs in a database; None if there is none, or it is damaged or of another version."""
    if not database.exists():
        return None
    try:
        with Store(database) as store:
            return store.loaded_runs()
    except (SchemaMismatch, duckdb.Error):
        return None


def remove_database(database: Path) -> None:
    for path in (database, database.with_name(database.name + ".wal")):
        path.unlink(missing_ok=True)


def add_answers(source: Path, target: Path) -> int:
    """Add the AI answers in one cache file that another lacks to it; return how many."""

    def lines(path: Path) -> list[str]:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return [line for line in text.split("\n") if line.strip()]

    known = {json.loads(line)["key"] for line in lines(target)}
    new = [line for line in lines(source) if json.loads(line)["key"] not in known]
    if new:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8", newline="\n") as file:
            file.writelines(line + "\n" for line in new)
    return len(new)


def collect_step(config: Config, http=None) -> int:
    sources = read_manifest(collect(config, http))["sources"]
    ads = sum(source["records"] for source in sources.values())
    print(f"Collected {count(ads, 'ad')} from {count(len(sources), 'source')}.")
    return 0


def pull_step(config: Config, container: Container) -> int:
    raw_dir, database = config.storage.raw_dir, config.storage.database
    names = container.names()
    raw_dir.mkdir(parents=True, exist_ok=True)
    database.parent.mkdir(parents=True, exist_ok=True)
    # Everything arrives in a folder of its own first, so that a broken copy is never used.
    with tempfile.TemporaryDirectory(dir=raw_dir.parent) as folder:
        inbox = Path(folder)
        if DATABASE in names:
            container.download(DATABASE, inbox / DATABASE)
            remove_database(database)
            shutil.move(inbox / DATABASE, database)
        loaded = loaded_runs(database)
        if loaded is None:  # load makes a new one, so it needs every run
            remove_database(database)

        stored = finished_runs(names)
        missing = stored - (loaded or set()) - {run.name for run in run_dirs(raw_dir)}
        if missing and missing == stored:
            container.download_all(RAW, inbox)
        else:
            for run in sorted(missing):
                container.download_all(f"{RAW}{run}/", inbox)
        for run in missing:
            shutil.rmtree(raw_dir / run, ignore_errors=True)  # an unfinished copy
            shutil.move(inbox / RAW / run, raw_dir / run)

        answers = 0
        for name in sorted(n for n in names if n.startswith(ANSWERS)):
            container.download(name, inbox / Path(name).name)
            answers += add_answers(inbox / Path(name).name, config.llm.cache_dir / Path(name).name)
    print(f"The container holds {count(len(stored), 'run')}, its database {len(loaded or [])}.")
    print(f"Pulled {count(len(missing), 'run')} and {count(answers, 'AI answer')}.")
    return 0


def load_step(config: Config) -> int:
    with open_store(config) as store:
        loaded = load(store, config.storage.raw_dir)
    print(f"Loaded {count(len(loaded), 'run')} with {count(sum(loaded.values()), 'ad')}.")
    return 0


def push_step(config: Config, container: Container) -> int:
    names = container.names()
    stored = finished_runs(names)
    new_runs = [run for run in run_dirs(config.storage.raw_dir) if run.name not in stored]
    for run in new_runs:
        for path in [*sorted(run.glob("*.jsonl")), run / "run.json"]:
            name = f"{RAW}{run.name}/{path.name}"
            if name not in names:  # left behind by an interrupted push
                container.upload(path, name)

    answers = 0
    with tempfile.TemporaryDirectory() as folder:
        for path in sorted(config.llm.cache_dir.glob("*.jsonl")):
            merged = Path(folder) / path.name
            if ANSWERS + path.name in names:
                container.download(ANSWERS + path.name, merged)
            new = add_answers(path, merged)
            if new:
                container.upload(merged, ANSWERS + path.name, overwrite=True)
            answers += new
    print(
        f"Added {count(len(new_runs), 'run')} and {count(answers, 'AI answer')} to the container."
    )

    loaded = loaded_runs(config.storage.database)
    lacking = (stored | {run.name for run in new_runs}) - (loaded or set())
    if loaded is None or lacking:
        print(f"Kept the container's database: the one here lacks {count(len(lacking), 'run')}. "
              "The next daily run loads what is missing.")  # fmt: skip
    else:
        container.upload(config.storage.database, DATABASE, overwrite=True)
        print(f"Replaced the database: it holds {count(len(loaded), 'run')}.")
    return 0


def check_step(config: Config) -> int:
    """Judge the newest run: a source that is on must return ads, and they must be readable."""
    run = run_dirs(config.storage.raw_dir)[-1]
    sources = read_manifest(run)["sources"]
    readable = Counter(job.source for job in parse_run(run))
    new: dict[str, int] | None = None
    if run.name in (loaded_runs(config.storage.database) or set()):
        with Store(config.storage.database) as store:
            new = dict(
                store.con.execute(
                    "SELECT source, count(*) FROM jobs WHERE first_run = ? GROUP BY source",
                    [run.name],
                ).fetchall()
            )

    failed = 0
    table = ["| Source | Ads | New | Result |", "| --- | ---: | ---: | --- |"]
    for name, result in sources.items():
        records, unreadable = result["records"], result["records"] - readable[name]
        if result["error"]:  # only the kind of error: its message can quote an ad
            problem = "FAILED: " + re.match(r"\w*", result["error"])[0]
        elif not records:
            problem = "FAILED: no ads"
        elif unreadable == records:
            problem = "FAILED: no ad could be read"
        else:
            problem = ""
        failed += bool(problem)
        notes = [problem or "ok"]
        if unreadable and not problem:
            notes.append(f"{count(unreadable, 'ad')} could not be read")
        if result["incomplete"]:
            notes.append("incomplete, see run.json")
        first_seen = "?" if new is None else new.get(name, 0)
        table.append(f"| {name} | {records} | {first_seen} | {', '.join(notes)} |")
    print(f"Run {run.name}\n\n" + "\n".join(table))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(f"### Run {run.name}\n\n" + "\n".join(table) + "\n")
    if not sources:
        print("\nNo source is switched on.")
    return 1 if failed or not sources else 0


def storage() -> Container:
    account, name = os.environ.get("JOBS_ACCOUNT"), os.environ.get("JOBS_CONTAINER")
    if not account or not name:
        raise StorageError("Set JOBS_ACCOUNT and JOBS_CONTAINER first (deploy/README.md).")
    return Container(account, name)


STEPS = {
    "collect": collect_step,
    "pull": lambda config: pull_step(config, storage()),
    "load": load_step,
    "push": lambda config: push_step(config, storage()),
    "check": check_step,
}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in STEPS:
        print(f"usage: python deploy/daily.py {'|'.join(STEPS)}", file=sys.stderr)
        return 2
    logging.disable(logging.CRITICAL)  # the package's log messages can quote an ad
    try:
        return STEPS[argv[0]](load_config())
    except StorageError as err:
        print(err, file=sys.stderr)
    except Exception as err:  # the kind and place of the error, not its message
        frames = traceback.extract_tb(err.__traceback__)
        places = " > ".join(f"{Path(f.filename).name}:{f.lineno}" for f in frames)
        print(f"{argv[0]} failed: {type(err).__name__} at {places}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
