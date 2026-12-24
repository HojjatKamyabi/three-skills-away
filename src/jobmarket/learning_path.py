"""The learning path: which skills to learn next for a target role, and how many jobs they bring.

``learning_path`` is a pure function: a target role, the known skills and the counted jobs go in,
the answer comes out. Everything that shows a learning path calls it. ``counted_jobs`` picks the
jobs from the database. The words and the rule are explained in docs/learning-path.md.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal

from jobmarket.config import LearningPathConfig
from jobmarket.fields import TARGET_ROLES
from jobmarket.skills import SkillMap, skill_key
from jobmarket.store import Store

STEPS = 3

# Without these extracted fields a job cannot be counted: a figure would silently be too low.
NEEDED_FIELDS = {
    "must_have_skills", "role", "seniority", "years_experience_min", "german_level", "ad_language",
}  # fmt: skip
GERMAN_ASKED = {"basic", "good", "fluent", "native"}
JUNIOR_LEVELS = {"intern", "working_student", "junior", "internship"}
JUNIOR_YEARS = 1


@dataclass(frozen=True)
class CountedJob:
    """The facts of one counted job. It has nothing that says which job it is.

    Every skill has one spelling across all jobs, as ``counted_jobs`` returns them.
    """

    role: str  # one of TARGET_ROLES
    must_have: tuple[frozenset[str], ...]  # groups without broad skills; one of a group is enough
    broad: frozenset[str] = frozenset()  # the broad skills among the must-haves
    asks_german: bool | None = None  # None: the ad does not mention it
    language: str | None = None  # german, english or other
    open_to_juniors: bool = False


@dataclass(frozen=True)
class NotCounted:
    """A known skill that does not change the answer."""

    skill: str
    # broad: a whole field; unknown: not in the skill list and in none of the jobs;
    # not asked for: in the skill list, but none of the jobs requires it
    reason: Literal["broad", "unknown", "not asked for"]


@dataclass(frozen=True)
class Step:
    skill: str
    within_reach: int  # jobs, once this skill and those of the steps before are known


@dataclass(frozen=True)
class Figures:
    """Numbers of jobs, all out of ``Answer.basis``."""

    within_reach: int
    steps: tuple[Step, ...]  # fewer than three when every job is within reach before that
    asks_german: int
    german_not_mentioned: int  # written in German, but silent on whether German is needed
    open_to_juniors: int
    broad: tuple[tuple[str, int], ...]  # broad skills and the jobs that expect them, most first


@dataclass(frozen=True)
class Answer:
    role: str
    basis: int  # counted jobs of the role
    known: tuple[str, ...]  # the known skills that count, by canonical name
    not_counted: tuple[NotCounted, ...]
    figures: Figures | None  # None: too few counted jobs for an answer


def learning_path(
    role: str,
    known: Iterable[str],
    jobs: Iterable[CountedJob],
    skills: SkillMap,
    rules: LearningPathConfig,
) -> Answer:
    """Answer: with these known skills, what should I learn next for this target role?"""
    if role not in TARGET_ROLES:
        raise ValueError(f"unknown target role '{role}'; there are {sorted(TARGET_ROLES)}")
    jobs = [job for job in jobs if job.role == role]
    have, not_counted = check_known(known, jobs, skills)
    if len(jobs) < rules.min_jobs:
        return Answer(role, len(jobs), have, not_counted, figures=None)

    needed = [skills_needed(job.must_have, rules) for job in jobs]
    learned = set(have)
    now = reached = within_reach(jobs, needed, learned)
    steps: list[Step] = []
    while len(steps) < STEPS and reached < len(jobs):
        skill = next_skill(jobs, needed, learned)
        learned.add(skill)
        reached = within_reach(jobs, needed, learned)
        steps.append(Step(skill, reached))

    broad = Counter(name for job in jobs for name in job.broad)
    return Answer(
        role,
        len(jobs),
        have,
        not_counted,
        Figures(
            within_reach=now,
            steps=tuple(steps),
            asks_german=sum(job.asks_german is True for job in jobs),
            german_not_mentioned=sum(
                job.asks_german is None and job.language == "german" for job in jobs
            ),
            open_to_juniors=sum(job.open_to_juniors for job in jobs),
            broad=tuple(sorted(broad.items(), key=lambda item: (-item[1], item[0]))),
        ),
    )


def check_known(
    known: Iterable[str], jobs: list[CountedJob], skills: SkillMap
) -> tuple[tuple[str, ...], tuple[NotCounted, ...]]:
    """Known skills by the name the jobs use, and those that do not count, with the reason."""
    asked = {skill_key(name): name for job in jobs for group in job.must_have for name in group}
    have: dict[str, None] = {}  # dicts keep the order and drop repetitions
    not_counted: dict[NotCounted, None] = {}
    for text in known:
        if not text.strip():
            continue
        name = skills.canonical(text)
        if name in skills.broad:
            not_counted[NotCounted(name, "broad")] = None
        elif skill_key(name) in asked:
            have[asked[skill_key(name)]] = None
        else:
            reason = "not asked for" if skills.is_known(text) else "unknown"
            not_counted[NotCounted(name, reason)] = None
    return tuple(have), tuple(not_counted)


def without_broad(
    groups: Iterable[Iterable[str]], broad: Iterable[str]
) -> tuple[frozenset[str], ...]:
    """The must-have groups that count. "RAG or LLMs" keeps RAG, and a repeated group is one."""
    kept = (frozenset(group) - frozenset(broad) for group in groups)
    return tuple(dict.fromkeys(group for group in kept if group))


def skills_needed(must_have: tuple[frozenset[str], ...], rules: LearningPathConfig) -> int:
    """How many of a job's must-haves to know for it to be within reach."""
    share = Fraction(str(rules.within_reach))  # exact: 0.56 of 25 is 14, not 14.000000000000002
    return math.ceil(share * len(must_have))


def within_reach(jobs: list[CountedJob], needed: list[int], known: set[str]) -> int:
    """How many jobs have as many must-haves met as they need."""
    return sum(
        sum(not group.isdisjoint(known) for group in job.must_have) >= need
        for job, need in zip(jobs, needed, strict=True)
    )


def next_skill(jobs: list[CountedJob], needed: list[int], known: set[str]) -> str:
    """The skill that brings the most jobs within reach.

    If skills tie, it is the one that raises the average share of must-haves met the most, then
    the first in the alphabet. The shares are added up as whole numbers, so that the order of the
    jobs cannot change the result by a rounding error.
    """
    brings: Counter[str] = Counter()
    share: Counter[str] = Counter()
    whole = math.lcm(*(len(job.must_have) for job in jobs))
    for job, need in zip(jobs, needed, strict=True):
        unmet = [group for group in job.must_have if group.isdisjoint(known)]
        missing = need - (len(job.must_have) - len(unmet))
        for skill, groups in Counter(name for group in unmet for name in group).items():
            brings[skill] += 0 < missing <= groups
            share[skill] += groups * whole // len(job.must_have)
    return min(share, key=lambda name: (-brings[name], -share[name], name.casefold(), name))


def counted_jobs(
    store: Store, skills: SkillMap, rules: LearningPathConfig, now: datetime
) -> tuple[list[CountedJob], Counter[str]]:
    """The unique jobs that count, and how many were left out, by the first rule they failed.

    ``now`` is in UTC without a time zone, like the times in the database.
    """
    rows = store.con.execute(
        "SELECT first_seen, target_role, must_have_skills, extracted FROM job_fields ORDER BY uid"
    ).fetchall()
    ads = [
        (first_seen, role, json.loads(must_have or "[]"), json.loads(extracted or "{}"))
        for first_seen, role, must_have, extracted in rows
    ]
    names = one_spelling(name for _, _, groups, _ in ads for group in groups for name in group)
    oldest = now - timedelta(days=rules.max_age_days)
    jobs: list[CountedJob] = []
    left_out: Counter[str] = Counter()
    for first_seen, role, groups, facts in ads:
        named = [frozenset(names[skill_key(name)] for name in group) for group in groups]
        must_have = without_broad(named, skills.broad)
        if not facts:
            left_out["not read by the AI yet"] += 1
        elif not NEEDED_FIELDS <= facts.keys():
            left_out["read by the AI without all the fields the path needs"] += 1
        elif role is None:
            left_out["not one of the four target roles"] += 1
        elif first_seen < oldest:
            left_out[f"first seen more than {rules.max_age_days} days ago"] += 1
        elif len(must_have) < rules.min_must_haves:
            left_out[f"fewer than {rules.min_must_haves} must-have skills"] += 1
        else:
            jobs.append(
                CountedJob(
                    role=role,
                    must_have=must_have,
                    broad=frozenset().union(*named) & skills.broad,
                    asks_german=asks_german(facts["german_level"]),
                    language=facts["ad_language"],
                    open_to_juniors=open_to_juniors(facts),
                )
            )
    return jobs, left_out


def one_spelling(names: Iterable[str]) -> dict[str, str]:
    """Comparison key -> the most used spelling. Skills that are not in skills.yaml are stored as
    each ad writes them, so "Data Vault" and "data vault" would otherwise be two skills."""
    result: dict[str, str] = {}
    for name, _ in sorted(Counter(names).items(), key=lambda item: (-item[1], item[0])):
        result.setdefault(skill_key(name), name)
    return result


def asks_german(level: str | None) -> bool | None:
    """True at any level, False if the ad says German is not needed, None if it is silent."""
    return True if level in GERMAN_ASKED else False if level == "none" else None


def open_to_juniors(facts: dict) -> bool:
    """The ad says junior, graduate, intern or working student, or asks for a year at most."""
    years = facts["years_experience_min"]
    return (
        facts["seniority"] in JUNIOR_LEVELS
        or facts.get("contract_type") in JUNIOR_LEVELS
        or (years is not None and years <= JUNIOR_YEARS)
    )


def per_100(jobs: int, basis: int) -> int:
    """A number of jobs as "N of 100". 0 and 100 are kept for none and all of them."""
    if jobs in (0, basis):
        return 100 if jobs else 0
    return min(99, max(1, math.floor(100 * jobs / basis + 0.5)))
