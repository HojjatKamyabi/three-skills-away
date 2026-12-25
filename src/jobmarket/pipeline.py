"""The two pipeline steps: collect (network -> raw files) and load (raw files -> database)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path

from jobmarket import __version__
from jobmarket.config import Config
from jobmarket.http import Http
from jobmarket.models import Job
from jobmarket.raw import read_manifest, read_records, run_dirs, write_manifest, write_records
from jobmarket.sources import SOURCES
from jobmarket.store import Store, utc_naive
from jobmarket.text import scrub_pii

log = logging.getLogger(__name__)


def collect(config: Config, http: Http | None = None) -> Path:
    """Fetch every enabled source into a new run folder and return its path.

    One failing source is logged in run.json and does not stop the others. What it returned
    before it failed is kept. A source that a limit cut short says so in ``incomplete``.
    """
    http = http or Http(delay_s=config.request_delay_s)
    started = datetime.now(timezone.utc)
    run_dir = config.storage.raw_dir / started.strftime("%Y%m%dT%H%M%SZ")
    suffix = 1
    while run_dir.exists():  # two runs within the same second
        suffix += 1
        run_dir = run_dir.with_name(f"{started:%Y%m%dT%H%M%SZ}-{suffix}")
    run_dir.mkdir(parents=True)
    run_id = run_dir.name
    results: dict[str, dict] = {}

    for name, source_class in SOURCES.items():
        if not getattr(config.sources, name).enabled:
            continue
        source = source_class(http, config)
        limit = config.search.max_jobs_per_source
        log.info("collecting %s (max %d jobs)", name, limit)
        path, error = run_dir / f"{name}.jsonl", None
        try:
            records = source.collect()
            written = write_records(path, islice(records, limit))
            if written == limit and next(records, None) is not None:
                source.incomplete = f"stopped at max_jobs_per_source ({limit}): more jobs match"
        except Exception as err:  # keep going with the other sources
            log.exception("%s failed", name)
            error = repr(err)
        count = sum(1 for _ in read_records(path)) if path.exists() else 0
        results[name] = {"records": count, "error": error, "incomplete": source.incomplete}

    write_manifest(
        run_dir,
        {
            "run_id": run_id,
            "started_at": started.isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "version": __version__,
            "config": config.model_dump(mode="json"),
            "sources": results,
        },
    )
    return run_dir


def parse_run(run_dir: Path) -> list[Job]:
    """Turn every raw record of one run into Jobs, with personal data removed."""
    jobs = []
    for path in sorted(run_dir.glob("*.jsonl")):
        source_class = SOURCES.get(path.stem)
        if source_class is None:
            log.warning("unknown source file %s, skipped", path.name)
            continue
        for record in read_records(path):
            try:
                job = source_class.parse(record)
            except Exception:  # one odd record must not block the whole run
                log.exception("could not parse %s %s", record.source, record.source_id)
                continue
            jobs.append(job.model_copy(update={"description": scrub_pii(job.description)}))
    return jobs


def load_run(store: Store, run_dir: Path) -> int:
    manifest = read_manifest(run_dir)
    jobs = parse_run(run_dir)
    store.save_jobs(jobs, manifest["run_id"], utc_naive(manifest["started_at"]))
    store.save_run(manifest)
    return len(jobs)


def load(store: Store, raw_dir: Path, rebuild: bool = False) -> dict[str, int]:
    """Load runs that are not in the database yet (or all of them, in order, with rebuild)."""
    if rebuild:
        store.reset()
    done = store.loaded_runs()
    loaded = {}
    for run_dir in run_dirs(raw_dir):
        if run_dir.name not in done:
            loaded[run_dir.name] = load_run(store, run_dir)
    return loaded
