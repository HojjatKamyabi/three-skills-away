"""What is said about one ad, in the same shape whoever says it: a person who labelled it, the AI,
or the keyword baseline. That is what makes them comparable (docs/gold-set.md)."""

from __future__ import annotations

from pydantic import BaseModel

from jobmarket.fields import target_role
from jobmarket.learning_path import asks_german, open_to_juniors
from jobmarket.skills import SkillMap


class AdFacts(BaseModel):
    must_have: list[list[str]]  # groups: knowing one skill of a group is enough
    nice_to_have: list[str]
    role: str | None  # one of the four target roles, or None for any other job
    asks_german: bool
    open_to_juniors: bool


def facts_from_answer(data: dict, text: str, skills: SkillMap) -> AdFacts:
    """The AI's answer for an ad, tidied exactly as `jobmarket extract` stores it."""
    found = skills.read_ad(text, data["must_have_skills"], data.get("nice_to_have_skills"))
    return AdFacts(
        must_have=found.must_have,
        nice_to_have=found.nice_to_have,
        role=target_role(data["role"]),
        asks_german=asks_german(data["german_level"]) is True,
        open_to_juniors=open_to_juniors(data),
    )
