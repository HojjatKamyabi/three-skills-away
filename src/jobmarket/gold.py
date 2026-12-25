"""The gold set: 100 ads labelled by hand, against which any extraction is measured.

``draw`` picks the ads once and writes them for Label Studio. ``read_export`` turns Label Studio's
export into labels. The ads' texts stay in the ignored data folder; the gold set file holds only
labels and ad numbers, so it can be public. See docs/gold-set.md.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from xml.sax.saxutils import quoteattr

from pydantic import BaseModel

from jobmarket.baseline import title_role
from jobmarket.config import GoldConfig
from jobmarket.extract import build_input
from jobmarket.facts import AdFacts
from jobmarket.skills import LONGEST_SKILL, SkillMap
from jobmarket.store import Store
from jobmarket.text import company_key

Half = Literal["first", "second"]
HALVES: tuple[Half, ...] = ("first", "second")

SIZE = 100
OTHER_JOBS = 10  # ads whose title names none of the four roles, to test that they are left out
PER_COMPANY = 3
MIN_TEXT = 500  # characters; a shorter ad has nothing to label
SEED = 20261223  # fixed, so that the draw can be repeated and is not a choice

# What the labelling screen shows -> what is stored. Kept in step with config/labelling.xml.
ROLE_LABELS = {
    "Data engineer": "data_engineer",
    "Data analyst / BI": "data_analyst",
    "Data scientist": "data_scientist",
    "AI/ML engineer": "ai_ml_engineer",
    "None of these": None,
}
YES_NO = {"Yes": True, "No": False}
SKILL_LIST = "<!-- skills -->"


class GoldError(ValueError):
    """Something the maintainer has to put right; the message says what."""


class DrawnAd(BaseModel):
    """An ad of the gold set with its text, as it was on the day of the draw."""

    ad: str  # ad_number(uid)
    uid: str
    half: Half
    company: str
    title: str
    description: str


class GoldAd(AdFacts):
    """The labels of one ad. This is what is published, so it holds nothing from the ad itself."""

    ad: str
    half: Half


def ad_number(uid: str) -> str:
    """The number of an ad in the gold set. Not the source's own: Arbeitnow's has the title in it,
    and the gold set is public. Whoever has the raw files can calculate it again."""
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()[:12]


# --- Drawing the ads -------------------------------------------------------------------------


def draw(store: Store, skills: SkillMap, gold: GoldConfig) -> list[DrawnAd]:
    """Choose the ads and write the files for Label Studio. Works once."""
    for path in (ads_file(gold), gold.labels_file):
        if path.exists():
            raise GoldError(
                f"The gold set was already drawn: {path} exists. It is drawn only once, because "
                "a new draw would mix ads that were already looked at with unseen ones."
            )
    rows = store.con.execute(
        "SELECT uid, source, coalesce(company, ''), title, description FROM jobs_unique "
        "WHERE length(description) >= ? ORDER BY uid",
        [MIN_TEXT],
    ).fetchall()
    rng = random.Random(SEED)
    ads = split(choose(rows, rng), rng)

    setup = gold.setup_file.read_text(encoding="utf-8")
    choices = "\n".join(
        f"        <Choice value={quoteattr(name)}/>"
        for name in sorted((skill.name for skill in skills.skills), key=str.casefold)
    )
    gold.folder.mkdir(parents=True, exist_ok=True)
    (gold.folder / "labelling.xml").write_text(
        setup.replace(SKILL_LIST, choices.lstrip()), encoding="utf-8"
    )
    for half in HALVES:
        tasks = [
            {"data": {"ad": ad.ad, "text": build_input(ad.title, ad.description, None)}}
            for ad in ads
            if ad.half == half
        ]
        path = gold.folder / f"{half}-half.json"
        path.write_text(json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")
    write_lines(ads_file(gold), ads)  # last: this file says that the draw is complete
    return ads


def choose(rows: list[tuple], rng: random.Random, size: int = SIZE) -> list[tuple]:
    """Ads at random, but spread as evenly as possible over the roles, then over the sources."""
    rows = rng.sample(rows, len(rows))
    role = {row[0]: title_role(row[3]) for row in rows}
    chosen: list[tuple] = []
    roles: Counter[str | None] = Counter()
    sources: Counter[tuple] = Counter()
    companies: Counter[str] = Counter()
    texts: set[str] = set()
    while len(chosen) < size:
        # Texts: some companies post one ad for several cities.
        rows = [
            row
            for row in rows
            if companies[group_of(row)] < PER_COMPANY
            and row[4] not in texts
            and not (role[row[0]] is None and roles[None] >= OTHER_JOBS)
        ]
        if not rows:
            raise GoldError(
                f"Only {len(chosen)} different ads can be drawn, with at most {PER_COMPANY} per "
                f"company. {size} are needed: collect more jobs first."
            )
        row = min(rows, key=lambda r: (roles[role[r[0]]], sources[role[r[0]], r[1]]))
        rows.remove(row)
        chosen.append(row)
        roles[role[row[0]]] += 1
        sources[role[row[0]], row[1]] += 1
        companies[group_of(row)] += 1
        texts.add(row[4])
    return chosen


def group_of(row: tuple) -> str:
    """What must stay in one half: the company, or the ad itself if no company is named."""
    return company_key(row[2]) or row[0]


def split(rows: list[tuple], rng: random.Random) -> list[DrawnAd]:
    """Two halves of the same size at random; all ads of one company go into the same half."""
    groups: dict[str, list[tuple]] = defaultdict(list)
    for row in rows:
        groups[group_of(row)].append(row)
    halves: dict[Half, list[tuple]] = {half: [] for half in HALVES}
    # Companies in random order, but those with several ads first: single ads even out the sizes.
    for group in sorted(rng.sample(list(groups.values()), len(groups)), key=len, reverse=True):
        smaller = min(rng.sample(HALVES, 2), key=lambda half: len(halves[half]))
        halves[smaller].extend(group)
    return [
        DrawnAd(
            ad=ad_number(uid),
            uid=uid,
            half=half,
            company=company,
            title=title,
            description=description,
        )
        for half in HALVES
        for uid, _, company, title, description in rng.sample(halves[half], len(halves[half]))
    ]


# --- From Label Studio to the gold set -------------------------------------------------------


@dataclass
class Export:
    """What was read from Label Studio's export."""

    labels: list[GoldAd] = field(default_factory=list)
    not_labelled: list[str] = field(default_factory=list)  # ads without a submitted label
    to_check: list[str] = field(default_factory=list)  # possible slips, one line each
    notes: list[str] = field(default_factory=list)  # what the labeller wrote down


def read_export(tasks: list[dict], ads: Iterable[DrawnAd], skills: SkillMap) -> Export:
    drawn = {ad.ad: ad for ad in ads}
    export = Export()
    problems: list[str] = []
    for task in tasks:
        number = task.get("data", {}).get("ad") if isinstance(task, dict) else None
        if number not in drawn:
            raise GoldError(
                "This file has a task that is not one of the drawn ads. Export the project as "
                "JSON (not JSON-MIN or CSV), and use the files that `jobmarket gold draw` wrote."
            )
        done = [a for a in task.get("annotations") or [] if not a.get("was_cancelled")]
        if not done:
            export.not_labelled.append(number)
            continue
        latest = max(done, key=lambda a: a.get("updated_at") or a.get("created_at") or "")
        answers = {item["from_name"]: item["value"] for item in latest["result"]}
        try:
            label = to_label(answers, drawn[number], skills)
        except GoldError as err:
            problems.append(f"{number}: {err}")
            continue
        export.labels.append(label)
        export.to_check += [f"{number}: {slip}" for slip in slips(label, drawn[number], skills)]
        export.notes += [f"{number}: {note}" for note in typed(answers, "note")]
    if problems:
        raise GoldError("Correct these labels in Label Studio, then export again:\n"
                        + "\n".join(f"  {problem}" for problem in problems))  # fmt: skip
    return export


def to_label(answers: dict, ad: DrawnAd, skills: SkillMap) -> GoldAd:
    """One submitted label. Every requirement is a group; typed ones may name alternatives."""
    must_have = [[name] for name in picked(answers, "must_have")]
    must_have += [line.split(",") for line in typed(answers, "must_have_typed")]
    nice = picked(answers, "nice_to_have")
    nice += [name for line in typed(answers, "nice_to_have_typed") for name in line.split(",")]
    for name in [*(name for group in must_have for name in group), *nice]:
        if len(name.split()) > LONGEST_SKILL or len(name) > 50:
            raise GoldError(
                "a typed skill is too long. Type only the skill's name: the gold set is public "
                "and must not hold text from the ad"
            )
    tidy = skills.tidy(must_have, nice)
    return GoldAd(
        ad=ad.ad,
        half=ad.half,
        must_have=tidy.must_have,
        nice_to_have=tidy.nice_to_have,
        role=chosen(answers, "role", ROLE_LABELS),
        asks_german=chosen(answers, "asks_german", YES_NO),
        open_to_juniors=chosen(answers, "open_to_juniors", YES_NO),
    )


def picked(answers: dict, name: str) -> list[str]:
    """Skills picked from the list. Label Studio stores each one as a path in a tree."""
    return [path[-1] for path in answers.get(name, {}).get("taxonomy", [])]


def typed(answers: dict, name: str) -> list[str]:
    """The lines typed into a text field."""
    text = answers.get(name, {}).get("text", [])
    lines = [text] if isinstance(text, str) else text
    return [line.strip() for entry in lines for line in entry.splitlines() if line.strip()]


def chosen(answers: dict, name: str, meaning: dict):
    choice = (answers.get(name, {}).get("choices") or [None])[0]
    if choice not in meaning:
        raise GoldError(f"no answer for {name.replace('_', ' ')}")
    return meaning[choice]


def slips(label: GoldAd, ad: DrawnAd, skills: SkillMap) -> list[str]:
    """Labels that look like a slip of the hand. They are kept, but worth a second look."""
    text = build_input(ad.title, ad.description, None)
    missing = skills.read_ad(text, label.must_have, label.nice_to_have).dropped
    result = [
        f"'{name}' is not in the ad. Correct the label, or if the ad spells it differently, add "
        "that spelling to config/skills.yaml"
        for name in missing
    ]
    alone = {group[0] for group in label.must_have if len(group) == 1}
    for group in label.must_have:
        if len(group) > 1 and alone & set(group):
            names = ", ".join(sorted(alone & set(group)))
            result.append(f"'{names}' is required on its own and also one of several alternatives")
    return result


# --- Files -----------------------------------------------------------------------------------


def ads_file(gold: GoldConfig) -> Path:
    return gold.folder / "ads.jsonl"


def read_drawn(gold: GoldConfig) -> list[DrawnAd]:
    path = ads_file(gold)
    if not path.exists():
        raise GoldError(f"{path} does not exist. Run `jobmarket gold draw` first.")
    return [DrawnAd.model_validate_json(line) for line in lines_of(path)]


def read_labels(gold: GoldConfig) -> list[GoldAd]:
    path = gold.labels_file
    return [GoldAd.model_validate_json(line) for line in lines_of(path)] if path.exists() else []


def add_labels(gold: GoldConfig, new: list[GoldAd]) -> list[GoldAd]:
    """Write labels to the gold set file. An ad that is already there gets its new label."""
    labels = {label.ad: label for label in [*read_labels(gold), *new]}
    result = sorted(labels.values(), key=lambda label: (label.half, label.ad))
    write_lines(gold.labels_file, result)
    return result


def lines_of(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def write_lines(path: Path, records: Iterable[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(record.model_dump_json() + "\n" for record in records)
    path.write_text(text, encoding="utf-8", newline="\n")
