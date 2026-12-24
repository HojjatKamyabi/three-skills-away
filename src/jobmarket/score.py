"""Score an extraction against the gold set: how often is it right about an ad?

Every score is a sum over the ads divided by another sum over the ads, so one table of pairs per
ad is enough for all scores and for their 95% bootstrap intervals. What the scores mean is
explained in docs/gold-set.md.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Hashable
from dataclasses import dataclass
from statistics import quantiles

from jobmarket.config import LearningPathConfig
from jobmarket.facts import AdFacts
from jobmarket.gold import GoldAd
from jobmarket.learning_path import skills_needed, without_broad
from jobmarket.skills import SkillMap, skill_key

RESAMPLES = 2000
SEED = 1

PRECISION, RECALL, F1 = "precision", "recall", "F1"
ROLE, GERMAN, JUNIORS = "target role", "asks for German", "open to juniors"

# Starting points to compare "within reach" on, from few known skills to many.
KNOWN_SKILLS = (
    ("Python", "SQL"),
    ("SQL", "Excel", "Power BI"),
    ("Python", "SQL", "Git", "Docker", "AWS"),
    ("Python", "PyTorch", "scikit-learn", "LangChain", "Git", "Docker"),
)

# What an extraction says about each ad, by ad number. None: it gave no usable answer.
Extraction = dict[str, AdFacts | None]
Pairs = dict[Hashable, tuple[int, int]]  # score -> what one ad adds to its two sums


@dataclass(frozen=True)
class Score:
    value: float | None  # None: nothing to measure, such as the precision of no skills at all
    low: float | None = None  # the 95% bootstrap interval
    high: float | None = None


@dataclass(frozen=True)
class Report:
    scores: list[dict[Hashable, Score]]  # one table per extraction, in the order given
    differences: dict[Hashable, Score]  # last extraction minus first; empty if there is only one
    missed: list[Counter[str]]  # per extraction: required skills it did not name
    wrong: list[Counter[str]]  # per extraction: skills it named that are not required
    no_answer: list[int]


def score(
    labels: list[GoldAd],
    extractions: list[Extraction],
    companies: dict[str, str],
    skills: SkillMap,
    rules: LearningPathConfig,
) -> Report:
    """Score extractions on the same ads. Ads of one company are resampled together, because
    they are written alike: counting them as independent would make the intervals too narrow."""
    tables: list[dict[str, Pairs]] = []
    missed: list[Counter[str]] = []
    wrong: list[Counter[str]] = []
    for extraction in extractions:
        table, not_named, not_required = {}, Counter(), Counter()
        for label in labels:
            found = extraction.get(label.ad)
            table[label.ad] = compare(label, found, skills, rules)
            required, named = names(label, skills), names(found, skills)
            not_named.update(required[key] for key in required.keys() - named.keys())
            not_required.update(named[key] for key in named.keys() - required.keys())
        tables.append(table)
        missed.append(not_named)
        wrong.append(not_required)

    groups: dict[str, list[str]] = {}
    for label in labels:
        groups.setdefault(companies[label.ad], []).append(label.ad)
    by_company = [[add(table[ad] for ad in ads) for ads in groups.values()] for table in tables]
    rng = random.Random(SEED)
    everyone = range(len(groups))
    samples = [rng.choices(everyone, k=len(groups)) for _ in range(RESAMPLES)]

    scores: list[dict[Hashable, Score]] = [{} for _ in extractions]
    differences: dict[Hashable, Score] = {}
    for name in compare(labels[0], None, skills, rules):
        values = [ratio(rows, name, everyone) for rows in by_company]
        spread = [[ratio(rows, name, sample) for sample in samples] for rows in by_company]
        for result, value, resampled in zip(scores, values, spread, strict=True):
            result[name] = Score(value, *interval(resampled))
        if len(extractions) > 1:
            differences[name] = Score(
                minus(values[-1], values[0]),
                *interval([minus(b, a) for a, b in zip(spread[0], spread[-1], strict=True)]),
            )
    no_answer = [sum(e.get(label.ad) is None for label in labels) for e in extractions]
    return Report(scores, differences, missed, wrong, no_answer)


def compare(
    label: AdFacts, found: AdFacts | None, skills: SkillMap, rules: LearningPathConfig
) -> Pairs:
    """What one ad adds to every score. No answer names no skill and is wrong on the rest."""
    required, named = names(label, skills), names(found, skills)
    right = len(required.keys() & named.keys())
    pairs: Pairs = {
        PRECISION: (right, len(named)),
        RECALL: (right, len(required)),
        F1: (2 * right, len(required) + len(named)),
        ROLE: (found is not None and found.role == label.role, 1),
        GERMAN: (found is not None and found.asks_german == label.asks_german, 1),
        JUNIORS: (found is not None and found.open_to_juniors == label.open_to_juniors, 1),
    }
    for known in KNOWN_SKILLS:
        same = found is not None and (
            within_reach(label, known, skills, rules) == within_reach(found, known, skills, rules)
        )
        pairs[known] = (same, 1)
    return pairs


def names(facts: AdFacts | None, skills: SkillMap) -> dict[str, str]:
    """The must-have skills, alternatives included: comparison key -> name."""
    if facts is None:
        return {}
    known = [skills.canonical(name) for group in facts.must_have for name in group]
    return {skill_key(name): name for name in known}


def within_reach(
    facts: AdFacts, known: tuple[str, ...], skills: SkillMap, rules: LearningPathConfig
) -> bool | None:
    """Is the job within reach? None if it names too few must-haves to be counted at all."""
    groups = [{skill_key(skills.canonical(name)) for name in group} for group in facts.must_have]
    must_have = without_broad(groups, {skill_key(name) for name in skills.broad})
    if len(must_have) < rules.min_must_haves:
        return None
    have = {skill_key(name) for name in known}
    return sum(not group.isdisjoint(have) for group in must_have) >= skills_needed(must_have, rules)


# --- Sums and intervals ----------------------------------------------------------------------


def add(rows) -> Pairs:
    total: dict[Hashable, list[int]] = {}
    for row in rows:
        for name, (part, whole) in row.items():
            pair = total.setdefault(name, [0, 0])
            pair[0] += part
            pair[1] += whole
    return {name: (part, whole) for name, (part, whole) in total.items()}


def ratio(rows: list[Pairs], name: Hashable, chosen) -> float | None:
    part = sum(rows[i][name][0] for i in chosen)
    whole = sum(rows[i][name][1] for i in chosen)
    return part / whole if whole else None


def minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def interval(values: list[float | None]) -> tuple[float | None, float | None]:
    """The middle 95% of the resampled scores."""
    known = [value for value in values if value is not None]
    if len(known) < 2:
        return None, None
    cuts = quantiles(known, n=40, method="inclusive")  # 2.5%, 5%, ... 97.5%
    return cuts[0], cuts[-1]
