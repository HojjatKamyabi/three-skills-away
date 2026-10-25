"""Command line: `jobmarket collect | load | stats | extract | app`. Run with --help for details."""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from pathlib import Path

from jobmarket import __version__
from jobmarket.config import DEFAULT_CONFIG, load_config
from jobmarket.pipeline import collect, load
from jobmarket.store import Store


def cmd_collect(args, config) -> int:
    run_dir = collect(config)
    print(f"Saved raw data to {run_dir}")
    if not args.no_load:
        cmd_load(args, config)
    return 0


def cmd_load(args, config) -> int:
    with Store(config.storage.database) as store:
        loaded = load(store, config.storage.raw_dir, rebuild=getattr(args, "rebuild", False))
        for run_id, count in loaded.items():
            print(f"Loaded run {run_id}: {count} jobs")
        if not loaded:
            print("Nothing new to load.")
        print_stats(store)
    return 0


def cmd_stats(args, config) -> int:
    with Store(config.storage.database) as store:
        print_stats(store)
    return 0


def print_stats(store: Store) -> None:
    rows = store.counts()
    print(f"\n{'source':<16}{'jobs':>7}{'unique':>8}  first seen  last seen")
    for source, jobs, unique, first, last in rows:
        print(f"{source:<16}{jobs:>7}{unique:>8}  {first}  {last}")
    if not rows:
        print("(no jobs yet)")


def cmd_extract(args, config) -> int:
    from jobmarket.extract import run_extract

    with Store(config.storage.database) as store:
        counts = run_extract(store, config.llm, limit=args.limit)
    print(f"Extracted {counts['done']} jobs, {counts['failed']} failed (retried next time).")
    return 0


def cmd_app(args, config) -> int:
    app = Path(__file__).with_name("app.py")
    env = {**os.environ, "JOBMARKET_DB": str(config.storage.database)}
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)], env=env)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobmarket", description=__doc__)
    parser.add_argument("--version", action="version", version=f"jobmarket {__version__}")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="YAML settings file")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug messages")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("collect", help="fetch new jobs from all enabled sources")
    p.add_argument("--no-load", action="store_true", help="only save raw files")
    p.set_defaults(func=cmd_collect)

    p = commands.add_parser("load", help="load raw runs into the database")
    p.add_argument("--rebuild", action="store_true", help="rebuild the database from all runs")
    p.set_defaults(func=cmd_load)

    commands.add_parser("stats", help="show jobs per source").set_defaults(func=cmd_stats)

    p = commands.add_parser("extract", help="extract skills with an LLM")
    p.add_argument("--limit", type=int, help="at most this many jobs")
    p.set_defaults(func=cmd_extract)

    commands.add_parser("app", help="open the dashboard").set_defaults(func=cmd_app)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not args.config.exists():
        parser.error(f"settings file not found: {args.config} (run from the project folder)")
    return args.func(args, load_config(args.config))
