"""LLM extraction of required skills and seniority (ported from v2; reworked in Phase 3).

Works with any OpenAI-compatible API (OpenRouter by default). The API key is read from the
environment variable named in the config (default ``LLM_API_KEY``), or from a ``.env`` file.
Each result records the model that actually answered (``model_served``), which can differ from
the requested one when a router such as OpenRouter picks the provider.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone

from jobmarket.config import LlmConfig
from jobmarket.store import Store

log = logging.getLogger(__name__)

PROMPT_VERSION = "v1"
MAX_DESCRIPTION_CHARS = 4000  # kept from v2; Phase 3 removes this limit
SENIORITY_LEVELS = [
    "Intern", "Entry", "Junior", "Mid", "Senior", "Lead", "Manager", "Director", "Executive",
    "Unknown",
]  # fmt: skip
SYSTEM_PROMPT = (
    "You are a job description analyzer. Extract the required skills and seniority level.\n"
    "Return ONLY a JSON object with two keys: 'required_skills' and 'seniority_level'.\n"
    "'required_skills' must be an array of concise technical skills "
    "(e.g. ['Python', 'SQL', 'AWS']). Do not include soft skills.\n"
    f"'seniority_level' must be exactly one of: {', '.join(SENIORITY_LEVELS)}.\n"
    "Do not include Markdown formatting or explanatory text."
)
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "job_intelligence",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "required_skills": {"type": "array", "items": {"type": "string"}},
                "seniority_level": {"type": "string", "enum": SENIORITY_LEVELS},
            },
            "required": ["required_skills", "seniority_level"],
            "additionalProperties": False,
        },
    },
}


def parse_response(content: str | None) -> dict | None:
    """Get the JSON object out of a model answer (tolerates Markdown fences and extra text)."""
    if not content or not content.strip():
        return None
    start, end = content.find("{"), content.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def normalise_result(data: dict) -> dict | None:
    """Clean skills (trimmed, no duplicates, max 30) and map seniority to the fixed list."""
    skills = data.get("required_skills") or []
    if isinstance(skills, str):
        skills = skills.split(",")
    if not isinstance(skills, list):
        return None
    clean, seen = [], set()
    for skill in skills:
        if isinstance(skill, str) and skill.strip() and skill.strip().lower() not in seen:
            seen.add(skill.strip().lower())
            clean.append(skill.strip())
    levels = {level.lower(): level for level in SENIORITY_LEVELS}
    seniority = data.get("seniority_level")
    seniority = (
        levels.get(seniority.strip().lower(), "Unknown")
        if isinstance(seniority, str)
        else "Unknown"
    )
    return {"required_skills": clean[:30], "seniority_level": seniority}


def extract_one(client, model: str, description: str) -> tuple[dict | None, str | None]:
    """Ask the model about one description. Returns (result or None, model that answered)."""
    text = re.sub(r"\s+", " ", description).strip()[:MAX_DESCRIPTION_CHARS]
    if not text:
        return {"required_skills": [], "seniority_level": "Unknown"}, None
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}],
        temperature=0,
        max_tokens=1000,
        response_format=RESPONSE_FORMAT,
        extra_body={"provider": {"require_parameters": True}},
    )
    served = getattr(response, "model", None)
    if not response.choices:
        return None, served
    data = parse_response(response.choices[0].message.content)
    return (normalise_result(data) if data else None), served


def make_client(llm: LlmConfig):
    try:
        from openai import OpenAI
    except ImportError as err:
        raise SystemExit("LLM extras missing: run `uv sync --extra llm`.") from err
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    api_key = os.environ.get(llm.api_key_env)
    if not api_key:
        raise SystemExit(f"Set {llm.api_key_env} (in your environment or a .env file).")
    return OpenAI(api_key=api_key, base_url=llm.base_url, max_retries=2, timeout=30.0)


def run_extract(store: Store, llm: LlmConfig, limit: int | None = None, client=None) -> dict:
    """Extract skills for unique jobs that have no extraction yet. Returns counts."""
    client = client or make_client(llm)
    query = """
        SELECT uid, description FROM jobs_unique
        WHERE uid NOT IN (SELECT uid FROM extractions)
        ORDER BY first_seen
    """
    rows = store.con.execute(query + (f" LIMIT {int(limit)}" if limit else "")).fetchall()
    counts = {"done": 0, "failed": 0}
    for uid, description in rows:
        try:
            result, served = extract_one(client, llm.model, description or "")
        except Exception as err:  # network or API error: try again next time
            log.warning("extraction failed for %s: %s", uid, type(err).__name__)
            result, served = None, None
        if result is None:
            counts["failed"] += 1
            continue
        store.con.execute(
            "INSERT OR REPLACE INTO extractions VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                uid,
                json.dumps(result["required_skills"], ensure_ascii=False),
                result["seniority_level"],
                llm.model,
                served,
                PROMPT_VERSION,
                datetime.now(timezone.utc).replace(tzinfo=None),
            ],
        )
        counts["done"] += 1
    return counts
