"""Map skill names an LLM writes ("py-spark", "Apache Spark") to one canonical name ("Spark"),
and check them against the ad they were read from."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel


class Skill(BaseModel):
    name: str
    category: str = "other"
    aliases: list[str] = []
    broad: bool = False  # a whole field, such as machine learning, not something to learn next


# A word, with what tells "C++", "C#" and "R&D" apart from "C" and "R".
WORD = re.compile(r"[^\W_]+(?:&[^\W_]+)*[+#]*")
LONGEST_SKILL = 6  # words


def skill_key(text: str) -> str:
    """Comparison key: lower case without spaces and punctuation, except + and #."""
    return "".join(WORD.findall(text.lower()))


def phrases(text: str) -> set[str]:
    """The comparison keys of every run of up to LONGEST_SKILL words in a text."""
    words = WORD.findall(text.lower())
    return {
        "".join(words[i : i + n])
        for n in range(1, LONGEST_SKILL + 1)
        for i in range(len(words) - n + 1)
    }


@dataclass
class AdSkills:
    """The skills of one ad, all by canonical name."""

    must_have: list[list[str]]  # groups: knowing one skill of a group is enough
    nice_to_have: list[str]
    all: list[str]
    dropped: list[str]  # named by the model, but not in the ad


class SkillMap:
    def __init__(self, skills: list[Skill]):
        self.skills = skills
        self.lookup: dict[str, Skill] = {}
        for skill in skills:
            for spelling in [skill.name, *skill.aliases]:
                key = skill_key(spelling)
                other = self.lookup.get(key)
                if other is not None and other.name != skill.name:
                    raise ValueError(
                        f"'{spelling}' is listed for both {other.name} and {skill.name}"
                    )
                self.lookup[key] = skill

    @classmethod
    def load(cls, path: Path) -> SkillMap:
        if not path.exists():
            return cls([])
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls([Skill.model_validate(item) for item in data.get("skills", [])])

    def canonical(self, text: str) -> str:
        """The canonical name for a known skill, otherwise the text as written."""
        skill = self.lookup.get(skill_key(text))
        return skill.name if skill else text.strip()

    def is_known(self, text: str) -> bool:
        return skill_key(text) in self.lookup

    @property
    def broad(self) -> set[str]:
        """The names of the broad skills."""
        return {skill.name for skill in self.skills if skill.broad}

    def normalise(self, skills: list[str]) -> list[str]:
        """Canonical names, without duplicates, in the original order."""
        result: list[str] = []
        for text in skills:
            name = self.canonical(text)
            if name and name not in result:
                result.append(name)
        return result

    def occurs(self, name: str, ad: set[str]) -> bool:
        """True if the ad's phrases contain this skill, as written or in any known spelling."""
        skill = self.lookup.get(skill_key(name))
        spellings = [name, *([skill.name, *skill.aliases] if skill else [])]
        return any(skill_key(spelling) in ad for spelling in spellings)

    def read_ad(
        self,
        text: str,
        must_have: Iterable[list[str]] = (),
        nice_to_have: list[str] | None = None,
        others: list[str] | None = None,
    ) -> AdSkills:
        """Tidy the skills a model named for one ad, and drop those the ad does not contain."""
        ad = phrases(text)
        dropped: list[str] = []

        def keep(names: list[str] | None) -> list[str]:
            names = names or []
            dropped.extend(name for name in names if not self.occurs(name, ad))
            return [name for name in names if self.occurs(name, ad)]

        found = self.tidy([keep(group) for group in must_have], keep(nice_to_have), keep(others))
        found.dropped = self.normalise(dropped)
        return found

    def tidy(
        self, must_have: Iterable[list[str]], nice_to_have: list[str], others: Iterable[str] = ()
    ) -> AdSkills:
        """Canonical names; a repeated requirement counts once, and must-have wins over nice."""
        groups: list[list[str]] = []
        for group in map(self.normalise, must_have):
            if group and not any(set(group) == set(other) for other in groups):
                groups.append(group)
        required = [name for group in groups for name in group]
        nice = [name for name in self.normalise(nice_to_have) if name not in required]
        return AdSkills(groups, nice, self.normalise([*required, *nice, *others]), dropped=[])
