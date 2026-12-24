"""LLM extraction: turn each unique job ad into the fields chosen in ``config.yaml``.

Steps for every job (see docs/extraction.md):

1. Build the input: job title + description (shortened only if ``max_input_chars`` is set).
2. Look the request up in the LLM cache. A hit costs nothing and gives the same answer again.
3. Otherwise ask the model, with the fields as a JSON Schema, and save the answer in the cache.
4. Clean the answer, map skills to canonical names, drop skills the ad does not contain, and
   store the result in the ``extractions`` table.

Works with any OpenAI-compatible API: OpenRouter, OpenAI, a local Ollama, or a custom URL.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from jobmarket.config import LlmConfig
from jobmarket.fields import FieldSpec, answer_model, clean_answer, target_role
from jobmarket.llm_cache import LlmCache, request_key
from jobmarket.skills import SkillMap
from jobmarket.store import Store

log = logging.getLogger(__name__)

MAX_ANSWER_TOKENS = 4000  # room for reasoning models, which "think" before they answer

# Headings that start the requirements part of an ad, used when an ad must be shortened.
REQUIREMENT_HEADINGS = (
    "ihr profil", "dein profil", "ihre qualifikationen", "deine qualifikationen",
    "anforderungen", "was du mitbringst", "was sie mitbringen", "das bringst du mit",
    "das bringen sie mit", "requirements", "qualifications", "your profile", "what you bring",
    "what you'll bring", "who you are", "about you", "must have",
)  # fmt: skip


class ExtractionStopped(RuntimeError):
    """A problem that affects every request (wrong key, rate limit, no connection)."""


@dataclass
class Counts:
    jobs: int = 0
    from_cache: int = 0
    new: int = 0
    failed: int = 0
    not_done: int = 0  # left for a later run because of --limit
    failures: list[str] = field(default_factory=list)
    dropped: Counter[str] = field(default_factory=Counter)  # skills their ad does not contain


# --- Input -----------------------------------------------------------------------------------


def fit_text(text: str, max_chars: int | None) -> str:
    """Return the text unchanged, or, if too long, its start plus the requirements section."""
    if max_chars is None or len(text) <= max_chars:
        return text
    lower = text.lower()
    starts = [lower.find(h) for h in REQUIREMENT_HEADINGS if lower.find(h) > 0]
    if not starts:
        return text[:max_chars]
    head = text[: max_chars // 4]
    start = min(starts)
    return head + "\n[...]\n" + text[start : start + max_chars - len(head) - 7]


def build_input(title: str, description: str | None, max_chars: int | None) -> str:
    return f"Job title: {title}\n\n{fit_text(description or '', max_chars)}".strip()


def render_prompt(template: str, fields: list[FieldSpec]) -> str:
    return template.replace("{fields}", "\n".join(f.prompt_line() for f in fields))


# --- Talking to the model --------------------------------------------------------------------


def make_client(llm: LlmConfig):
    """An OpenAI client pointed at the configured provider."""
    try:
        from openai import OpenAI
    except ImportError as err:
        raise ExtractionStopped("LLM extras missing: run `uv sync --extra llm`.") from err
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    api_key = os.environ.get(llm.api_key_env)
    if not api_key:
        if llm.provider != "ollama":
            raise ExtractionStopped(
                f"Set {llm.api_key_env} in your environment or in a .env file (see .env.example)."
            )
        api_key = "ollama"  # a local Ollama ignores the key, but the client needs one
    return OpenAI(api_key=api_key, base_url=llm.url, max_retries=2, timeout=120.0)


def ask(client, llm: LlmConfig, prompt: str, schema: dict, text: str) -> tuple[str, str | None]:
    """Send one request. Returns (answer text, model that answered)."""
    request = {
        "model": llm.model,
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "temperature": llm.temperature,
        "max_tokens": MAX_ANSWER_TOKENS,
    }
    if llm.structured_output:
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "job_fields", "strict": True, "schema": schema},
        }
    if llm.provider == "openrouter":
        # Only route to providers that support the answer format and temperature we ask for.
        request["extra_body"] = {"provider": {"require_parameters": True}}
    response = client.chat.completions.create(**request)
    content = response.choices[0].message.content if response.choices else None
    return content or "", getattr(response, "model", None)


def parse_json(content: str) -> dict | None:
    """The JSON object in a model's answer (tolerates Markdown fences or text around it)."""
    start, end = content.find("{"), content.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


# --- The extraction run ----------------------------------------------------------------------


class Reader:
    """One model with its prompt, answer format and cache."""

    def __init__(self, llm: LlmConfig):
        self.llm = llm
        self.fields = llm.selected_fields()
        self.schema = answer_model(self.fields).model_json_schema()
        self.prompt = render_prompt(llm.prompt_file.read_text(encoding="utf-8"), self.fields)
        self.prompt_hash = hashlib.sha256(self.prompt.encode("utf-8")).hexdigest()[:12]
        self.cache = LlmCache(llm.cache_dir, llm.model)

    def text(self, title: str, description: str | None) -> str:
        return build_input(title, description, self.llm.max_input_chars)

    def key(self, text: str) -> str:
        return request_key(self.llm.model, self.prompt, self.schema, text, self.llm.temperature)

    def cached(self, text: str) -> dict | None:
        """The model's stored answer for this text; None if it was never asked."""
        return self.cache.get(self.key(text))


def run_extract(
    store: Store,
    llm: LlmConfig,
    limit: int | None = None,
    dry_run: bool = False,
    client=None,
) -> Counts:
    """Extract fields for every unique job. Cached answers are reused; new calls stop at limit."""
    reader = Reader(llm)
    skills = SkillMap.load(llm.skills_file)
    dropped: Counter[str] = Counter()

    def keep(uid: str, entry: dict, text: str) -> None:
        dropped.update(save(store, uid, entry, llm, reader.prompt_hash, skills, text))

    ads = store.con.execute(
        "SELECT uid, title, description FROM jobs_unique ORDER BY first_seen, uid"
    ).fetchall()
    counts = read_ads(ads, reader, keep, limit, dry_run, client)
    counts.dropped = dropped
    return counts


def read_ads(
    ads: Iterable[tuple[str, str, str | None]],
    reader: Reader,
    keep: Callable[[str, dict, str], None] = lambda uid, entry, text: None,
    limit: int | None = None,
    dry_run: bool = False,
    client=None,
) -> Counts:
    """Have the model read ads (uid, title, description). ``keep`` gets every answer."""
    llm = reader.llm
    counts = Counts()
    todo = []
    for uid, title, description in ads:
        counts.jobs += 1
        text = reader.text(title, description)
        entry = reader.cached(text)
        if entry is not None:
            keep(uid, entry, text)
            counts.from_cache += 1
        else:
            todo.append((uid, text))

    if dry_run:
        counts.not_done = len(todo)
        return counts
    calls = todo if limit is None else todo[: max(limit, 0)]
    counts.not_done = len(todo) - len(calls)
    if not calls:
        return counts

    client = client or make_client(llm)
    from openai import APIConnectionError, APIStatusError, APITimeoutError

    for i, (uid, text) in enumerate(calls):
        if i and llm.delay_s:
            time.sleep(llm.delay_s)
        try:
            content, served = ask(client, llm, reader.prompt, reader.schema, text)
        except APITimeoutError:
            counts.failed += 1
            counts.failures.append(f"{uid}: timeout")
            continue
        except APIConnectionError as err:
            raise ExtractionStopped(f"Cannot reach {llm.url}: {err}") from err
        except APIStatusError as err:
            if err.status_code in (401, 402, 403, 404, 429):
                raise ExtractionStopped(_explain(err.status_code, llm)) from err
            counts.failed += 1
            counts.failures.append(f"{uid}: HTTP {err.status_code}")
            continue
        data = parse_json(content)
        if data is None:
            counts.failed += 1
            counts.failures.append(f"{uid}: answer was not JSON")
            continue
        entry = reader.cache.add(
            reader.key(text), provider=llm.provider, model_requested=llm.model,
            model_served=served, prompt_hash=reader.prompt_hash, raw=content,
            data=clean_answer(data, reader.fields),
        )  # fmt: skip
        keep(uid, entry, text)
        counts.new += 1
    return counts


def save(
    store: Store,
    uid: str,
    entry: dict,
    llm: LlmConfig,
    prompt_hash: str,
    skills: SkillMap,
    text: str,
) -> list[str]:
    """Store one answer. Returns the skills that were dropped because the ad has none of them."""
    data = entry["data"]
    found = skills.read_ad(
        text,
        data.get("must_have_skills") or [],
        data.get("nice_to_have_skills"),
        data.get("technical_skills"),
    )

    def as_json(field_name: str, value: list) -> str | None:  # NULL if the field was not asked for
        return json.dumps(value, ensure_ascii=False) if field_name in data else None

    store.con.execute(
        "INSERT OR REPLACE INTO extractions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            uid,
            entry["key"],
            llm.provider,
            llm.model,
            entry.get("model_served"),
            prompt_hash,
            datetime.fromisoformat(entry["created_at"])
            .astimezone(timezone.utc)
            .replace(tzinfo=None),
            json.dumps(data, ensure_ascii=False),
            json.dumps(found.all, ensure_ascii=False),
            as_json("must_have_skills", found.must_have),
            as_json("nice_to_have_skills", found.nice_to_have),
            target_role(data.get("role")),
        ],
    )
    return found.dropped


def _explain(status: int, llm: LlmConfig) -> str:
    return {
        401: f"The API key in {llm.api_key_env} was rejected (HTTP 401).",
        402: "The account has no credit left (HTTP 402).",
        403: "The provider refused the request (HTTP 403). Check the key's permissions.",
        404: f"Model '{llm.model}' was not found at {llm.url}, or none of its providers "
        "supports the answer format (HTTP 404). Check the model name, or try "
        "`structured_output: false`.",
        429: "Rate limit reached (HTTP 429). Wait, or raise `delay_s`, then run again: "
        "finished jobs are cached and will not be sent again.",
    }[status]
