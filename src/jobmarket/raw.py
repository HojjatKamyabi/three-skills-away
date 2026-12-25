"""The raw store: one folder per run, never changed after it is written.

    data/raw/<run_id>/
        run.json          what was run: version, settings, counts and errors per source
        <source>.jsonl    one RawRecord per line

See docs/raw-format.md for the full description.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path

from jobmarket.models import RawRecord


def write_records(path: Path, records: Iterable[RawRecord]) -> int:
    """Write records as JSON Lines; return how many were written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for record in records:
            file.write(record.model_dump_json() + "\n")
            count += 1
    return count


def read_records(path: Path) -> Iterator[RawRecord]:
    with open(path, encoding="utf-8") as file:
        for line in file:
            if line.strip():
                yield RawRecord.model_validate_json(line)


def write_manifest(run_dir: Path, manifest: dict) -> None:
    text = json.dumps(manifest, indent=2, ensure_ascii=False, default=str)
    (run_dir / "run.json").write_text(text + "\n", encoding="utf-8")


def read_manifest(run_dir: Path) -> dict:
    return json.loads((run_dir / "run.json").read_text(encoding="utf-8"))


def run_dirs(raw_dir: Path) -> list[Path]:
    """All finished runs (folders with a run.json), oldest first."""
    if not raw_dir.exists():
        return []
    return sorted(p for p in raw_dir.iterdir() if (p / "run.json").exists())
