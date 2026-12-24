"""Every LLM answer is saved once and reused, so re-running costs nothing and stays identical.

The cache is one JSON Lines file per model, in ``data/llm_cache/``. Each line holds the request
key, the raw answer and the cleaned fields. Like the raw job files, these files are data:
keep them to reproduce an extraction exactly, even if the provider changes its model later.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def request_key(model: str, prompt: str, schema: dict, text: str, temperature: float) -> str:
    """Same model + prompt + answer format + ad text + temperature => same key."""
    payload = json.dumps(
        {"model": model, "prompt": prompt, "schema": schema, "text": text, "t": temperature},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class LlmCache:
    def __init__(self, cache_dir: Path, model: str):
        safe_name = re.sub(r"[^\w.-]+", "_", model)
        self.path = cache_dir / f"{safe_name}.jsonl"
        self.entries: dict[str, dict] = {}
        if self.path.exists():
            with open(self.path, encoding="utf-8") as file:
                for line in file:
                    if line.strip():
                        entry = json.loads(line)
                        self.entries[entry["key"]] = entry

    def get(self, key: str) -> dict | None:
        return self.entries.get(key)

    def add(self, key: str, **values) -> dict:
        entry = {"key": key, "created_at": datetime.now(timezone.utc).isoformat(), **values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.entries[key] = entry
        return entry

    def __len__(self) -> int:
        return len(self.entries)
