"""Drawing the gold set, reading Label Studio's export, and the commands. Invented ads only."""

import json
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime

import pytest
from conftest import REPO
from test_extract import FakeClient

from jobmarket.baseline import title_role
from jobmarket.cli import main
from jobmarket.config import GoldConfig
from jobmarket.extract import Reader, read_ads
from jobmarket.gold import (
    ROLE_LABELS,
    YES_NO,
    GoldError,
    ad_number,
    add_labels,
    draw,
    read_drawn,
    read_export,
    read_labels,
)
from jobmarket.models import Job
from jobmarket.skills import SkillMap
from jobmarket.store import Store
from jobmarket.text import company_key

SKILLS = SkillMap.load(REPO / "config" / "skills.yaml")
TITLES = ["Data Engineer", "Data Analyst", "Data Scientist", "AI Engineer", "Product Manager"]
SOURCES = ["arbeitnow", "greenhouse", "ashby"]
FILLER = "We bake invented bread and look for somebody who likes invented data. " * 8
PROFILE = "Your profile: Python, SQL, and AWS or Azure. Ideally dbt. Data Vault. Good German."


def job(n: int, title: str, source: str, company: str, text: str | None = None) -> Job:
    text = text or f"Ad {n}. {PROFILE} {FILLER}"
    return Job(source=source, source_id=f"{title}-{n}".lower().replace(" ", "-"),
               title=f"{title} {n}", company=company, description=text)  # fmt: skip


def many_jobs() -> list[Job]:
    """240 jobs: 5 kinds of titles, 3 sources, two companies with many ads and 100 others. Then
    60 companies that share one text, and an ad that is too short."""
    jobs = []
    for n in range(240):
        company = ["Example GmbH", "Example", "Sample AG"][n % 3] if n < 60 else f"Firm {n % 100}"
        jobs.append(job(n, TITLES[n % 5], SOURCES[n % 7 % 3], company))
    same = f"{PROFILE} {FILLER}"
    jobs += [job(1000 + n, "Data Analyst", "ashby", f"Twin {n}", same) for n in range(60)]
    jobs.append(job(2000, "Data Analyst", "ashby", "Short", "Too short to label."))
    return jobs


@pytest.fixture
def gold(config, tmp_path):
    settings = GoldConfig(
        folder=tmp_path / "gold-data",
        labels_file=tmp_path / "gold" / "gold_set.jsonl",
        setup_file=REPO / "config" / "labelling.xml",
    )
    config.gold = settings
    return settings


@pytest.fixture
def store(config):
    with Store(config.storage.database) as store:
        store.save_jobs(many_jobs(), "run", datetime(2026, 12, 22))
        yield store


@pytest.fixture
def ads(store, gold):
    return draw(store, SKILLS, gold)


# --- Drawing -------------------------------------------------------------------------------------


def test_the_draw_is_spread_over_roles_and_sources(ads):
    assert len({ad.ad for ad in ads}) == 100
    roles = Counter(title_role(ad.title) for ad in ads)
    assert roles.pop(None) == 10
    assert len(roles) == 4 and max(roles.values()) - min(roles.values()) <= 1
    for role in roles:
        sources = Counter(ad.uid.split(":")[0] for ad in ads if title_role(ad.title) == role)
        assert len(sources) == 3 and max(sources.values()) - min(sources.values()) <= 1


def test_the_halves_are_equal_and_share_no_company(ads):
    halves = {half: [ad for ad in ads if ad.half == half] for half in ("first", "second")}
    assert [len(part) for part in halves.values()] == [50, 50]
    first, second = ({company_key(ad.company) for ad in part} for part in halves.values())
    assert first and second and not first & second
    # "Example GmbH" and "Example" are one company, and no company has more than three ads.
    assert max(Counter(company_key(ad.company) for ad in ads).values()) == 3


def test_short_and_repeated_ads_are_not_drawn(ads):
    assert all(len(ad.description) >= 500 for ad in ads)
    assert len({ad.description for ad in ads}) == 100


def test_the_ads_are_drawn_only_once(ads, store, gold):
    before = (gold.folder / "ads.jsonl").read_bytes()
    with pytest.raises(GoldError, match="already drawn"):
        draw(store, SKILLS, gold)
    (gold.folder / "ads.jsonl").unlink()  # the same jobs would give the same draw
    assert draw(store, SKILLS, gold) == ads
    assert (gold.folder / "ads.jsonl").read_bytes() == before
    (gold.folder / "ads.jsonl").unlink()
    add_labels(gold, [])
    with pytest.raises(GoldError, match="already drawn"):  # labels exist: never draw again
        draw(store, SKILLS, gold)


def test_too_few_jobs_draw_nothing(config, gold):
    with Store(config.storage.database) as store:
        store.save_jobs(many_jobs()[:90], "run", datetime(2026, 12, 22))
        with pytest.raises(GoldError, match="Only .* different ads"):
            draw(store, SKILLS, gold)
    assert not gold.folder.exists()


def test_the_files_for_label_studio(ads, gold):
    for half in ("first", "second"):
        tasks = json.loads((gold.folder / f"{half}-half.json").read_text(encoding="utf-8"))
        assert [task["data"]["ad"] for task in tasks] == [ad.ad for ad in ads if ad.half == half]
        assert all(task["data"].keys() == {"ad", "text"} and len(task) == 1 for task in tasks)
    assert tasks[0]["data"]["text"].startswith("Job title: ")
    assert read_drawn(gold) == ads

    screen = ET.parse(gold.folder / "labelling.xml")
    lists = {tag.get("name"): [c.get("value") for c in tag] for tag in screen.iter("Taxonomy")}
    assert lists.keys() == {"must_have", "nice_to_have"}
    assert all(sorted(names) == sorted(s.name for s in SKILLS.skills) for names in lists.values())
    choices = {tag.get("name"): [c.get("value") for c in tag] for tag in screen.iter("Choices")}
    assert choices == {
        "role": list(ROLE_LABELS), "asks_german": list(YES_NO), "open_to_juniors": list(YES_NO),
    }  # fmt: skip


def test_the_number_of_an_ad_does_not_show_its_title():
    number = ad_number("arbeitnow:data-engineer-berlin-1")
    assert len(number) == 12 and number == ad_number("arbeitnow:data-engineer-berlin-1")
    assert number != ad_number("arbeitnow:data-engineer-berlin-2") and int(number, 16)


# --- Reading labels ------------------------------------------------------------------------------


def annotation(picked=("Python",), typed=("SQL", "AWS, Azure"), role="Data engineer",
               german="Yes", juniors="No", nice=(), note=(), **more) -> dict:  # fmt: skip
    """One submitted label, in the format of Label Studio's JSON export."""
    answers = [
        ("must_have", "taxonomy", "taxonomy", [[name] for name in picked]),
        ("must_have_typed", "textarea", "text", list(typed)),
        ("nice_to_have_typed", "textarea", "text", list(nice)),
        ("role", "choices", "choices", [role]),
        ("asks_german", "choices", "choices", [german]),
        ("open_to_juniors", "choices", "choices", [juniors]),
        ("note", "textarea", "text", list(note)),
    ]
    result = [
        {"from_name": name, "to_name": "ad", "type": kind, "value": {key: value}, "id": name}
        for name, kind, key, value in answers
        if value and value != [None]
    ]
    return {"result": result, "was_cancelled": False, "updated_at": "2026-12-23T10:00:00Z", **more}


def task(ad, *annotations) -> dict:
    return {"id": 1, "data": {"ad": ad.ad, "text": "..."}, "annotations": list(annotations)}


def test_a_label_becomes_groups_of_canonical_skills(ads):
    label = annotation(typed=("postgres", "AWS, azure"), nice=("dbt, Python",), juniors="Yes")
    (label,) = read_export([task(ads[0], label)], ads, SKILLS).labels
    assert label.model_dump() == {
        "must_have": [["Python"], ["PostgreSQL"], ["AWS", "Azure"]],
        "nice_to_have": ["dbt"],  # Python is a must-have already
        "role": "data_engineer",
        "asks_german": True,
        "open_to_juniors": True,
        "ad": ads[0].ad,
        "half": ads[0].half,
    }


def test_an_ad_can_require_no_skill_and_have_none_of_the_roles(ads):
    label = annotation(picked=(), typed=(), role="None of these", german="No")
    (label,) = read_export([task(ads[0], label)], ads, SKILLS).labels
    assert (label.must_have, label.role, label.asks_german) == ([], None, False)


def test_the_last_submitted_label_counts(ads):
    old = annotation(typed=("Java",), updated_at="2026-12-23T09:00:00Z")
    skipped = annotation(typed=("Rust",), updated_at="2026-12-23T11:00:00Z", was_cancelled=True)
    tasks = [task(ads[0], annotation(), old, skipped), task(ads[1]), task(ads[2], skipped)]
    export = read_export(tasks, ads, SKILLS)
    assert [label.ad for label in export.labels] == [ads[0].ad]
    assert ["SQL"] in export.labels[0].must_have
    assert export.not_labelled == [ads[1].ad, ads[2].ad]


def test_a_missing_answer_is_named(ads):
    tasks = [task(ads[0], annotation(german=None)), task(ads[1], annotation(role=None))]
    with pytest.raises(GoldError) as error:
        read_export(tasks, ads, SKILLS)
    assert f"{ads[0].ad}: no answer for asks german" in str(error.value)
    assert f"{ads[1].ad}: no answer for role" in str(error.value)


def test_another_file_is_refused(ads):
    for tasks in ([{"ad": ads[0].ad, "role": "Data engineer"}], [{"data": {"ad": "x"}}], ["x"]):
        with pytest.raises(GoldError, match="not one of the drawn ads"):
            read_export(tasks, ads, SKILLS)


def test_slips_are_pointed_out(ads):
    label = annotation(picked=("Python", "AWS"), typed=("Pyhton", "AWS, Azure"), note=("Hm",))
    export = read_export([task(ads[0], label)], ads, SKILLS)
    assert len(export.labels) == 1 and export.notes == [f"{ads[0].ad}: Hm"]
    assert len(export.to_check) == 2
    assert "'Pyhton' is not in the ad" in export.to_check[0]
    assert "'AWS' is required on its own and also" in export.to_check[1]


@pytest.mark.parametrize("field", ["typed", "nice"])
def test_a_sentence_from_the_ad_is_refused(ads, field):
    label = annotation(**{field: ("We bake invented bread and look for somebody",)})
    with pytest.raises(GoldError, match="must not hold text from the ad") as error:
        read_export([task(ads[0], label)], ads, SKILLS)
    assert "bread" not in str(error.value)


def test_the_gold_set_file_holds_nothing_from_the_ads(ads, gold):
    tasks = [task(ad, annotation(note=("the bread case",))) for ad in ads]
    add_labels(gold, read_export(tasks, ads, SKILLS).labels)
    text = gold.labels_file.read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    keys = {"ad", "half", "role", "must_have", "nice_to_have", "asks_german", "open_to_juniors"}
    assert len(lines) == 100 and all(line.keys() == keys for line in lines)
    for ad in ads:
        assert ad.uid not in text and ad.title not in text and ad.company not in text
    assert "bread" not in text


def test_labels_are_added_and_replaced(ads, gold):
    first = read_export([task(ads[0], annotation()), task(ads[1], annotation())], ads, SKILLS)
    add_labels(gold, first.labels)
    again = read_export([task(ads[1], annotation(role="Data scientist"))], ads, SKILLS)
    later = read_export([task(ads[99], annotation())], ads, SKILLS)
    add_labels(gold, [*again.labels, *later.labels])
    labels = {label.ad: label for label in read_labels(gold)}
    assert len(labels) == 3 and labels[ads[1].ad].role == "data_scientist"
    assert labels[ads[0].ad].role == "data_engineer"


# --- The commands --------------------------------------------------------------------------------


@pytest.fixture
def command(config, gold, tmp_path, capsys):
    """A function that runs `jobmarket gold ...` and returns its exit code and output."""
    with Store(config.storage.database) as store:
        store.save_jobs(many_jobs(), "run", datetime(2026, 12, 22))
    file = tmp_path / "config.yaml"
    file.write_text(json.dumps(config.model_dump(mode="json")), encoding="utf-8")

    def run(*args: str) -> tuple[int, str]:
        capsys.readouterr()
        code = main(["--config", str(file), "gold", *args])
        return code, capsys.readouterr().out

    return run


def label_half(gold, half: str, path) -> str:
    """Label every ad of one half and export it, as the maintainer would."""
    tasks = [task(ad, annotation()) for ad in read_drawn(gold) if ad.half == half]
    path.write_text(json.dumps(tasks), encoding="utf-8")
    return str(path)


def test_from_the_draw_to_the_scores(command, gold, tmp_path):
    code, out = command("draw")
    assert code == 0 and "Drew 100 ads" in out
    code, out = command("draw")
    assert code == 1 and "already drawn" in out

    code, out = command("score")
    assert code == 1 and "no labels for the first half" in out
    code, out = command("labels", label_half(gold, "first", tmp_path / "first.json"))
    assert code == 0 and "50 labels read from first.json" in out
    assert "50 of 50 ads of the first half and 0 of 50 of the second" in out

    code, out = command("score")
    assert code == 0 and "first half: 50 of 50 ads are labelled" in out
    rows = {line[:54].strip(): line[54:].split() for line in out.splitlines()}
    # Required: Python, SQL, AWS, Azure. The baseline also names dbt, but not Data Vault.
    assert rows["precision"][0] == "80" and rows["recall"][0] == "100"
    # 2 of 3 requirements by the labels. The baseline makes 5 of them, and 2 of 5 is not enough.
    assert rows["Python, SQL"] == ["0", "(0", "to", "0)"]
    assert rows["Python, SQL, Git, Docker, AWS"] == ["100", "(100", "to", "100)"]
    assert "wrong most: dbt (50)" in out and "difference" not in out


def test_ads_that_are_missing_in_the_export_are_not_forgotten(command, gold, tmp_path):
    """Label Studio exports only ads with a label, unless a box is ticked."""
    command("draw")
    ads = read_drawn(gold)
    tasks = [task(ads[0], annotation()), task(ads[1], annotation(was_cancelled=True))]
    (tmp_path / "part.json").write_text(json.dumps(tasks), encoding="utf-8")
    code, out = command("labels", str(tmp_path / "part.json"))
    assert code == 0 and "1 labels read" in out
    assert f"Skipped or without a label: {ads[1].ad}" in out
    assert "1 of 50 ads of the first half and 0 of 50 of the second" in out


def test_the_second_half_is_scored_only_when_asked_for(command, gold, tmp_path):
    command("draw")
    command("labels", label_half(gold, "second", tmp_path / "second.json"))
    code, out = command("score")
    assert code == 1 and "no labels for the first half" in out and "%" not in out
    code, out = command("score", "--second-half")
    assert code == 0 and "second half: 50 of 50" in out
    _, out = command("extract", "--dry-run")
    assert "50 ads of the first half" in out and "50 LLM calls" in out


ANSWER = {
    "must_have_skills": [["Python"], ["SQL"], ["AWS", "Azure"]],
    "nice_to_have_skills": ["dbt"],
    "role": "data_engineer",
    "seniority": "unknown",
    "years_experience_min": None,
    "german_level": "good",
    "ad_language": "english",
}


def test_the_ai_is_scored_next_to_the_baseline(command, config, gold, tmp_path):
    command("draw")
    command("labels", label_half(gold, "first", tmp_path / "first.json"))
    code, out = command("score", "--ai")
    assert code == 1 and "has not read these ads" in out

    # 45 usable answers, and 5 that are no JSON.
    answers = iter([ANSWER] * 45 + ["sorry"] * 5)
    client = FakeClient(lambda request: next(answers))
    rows = [(ad.ad, ad.title, ad.description) for ad in read_drawn(gold) if ad.half == "first"]
    counts = read_ads(rows, Reader(config.llm), client=client)
    assert (counts.new, counts.failed) == (45, 5)

    code, out = command("score", "--ai")
    assert code == 0 and "difference" in out
    assert "no usable answer for 5 of 50 ads, counted as wrong" in out
    rows = {line[:54].strip(): line[54:].split() for line in out.splitlines()}
    assert rows["precision"][0] == "80" and rows["precision"][4] == "100"
    assert rows["recall"][4] == "90" and rows["recall"][8] == "-10"
    assert rows["asks for German"][4] == "90"


def test_a_model_that_is_not_asked_for_every_fact_is_not_scored(command, config, gold, tmp_path):
    command("draw")
    command("labels", label_half(gold, "first", tmp_path / "first.json"))
    config.llm = config.llm.model_copy(update={"fields": ["must_have_skills", "role"]})
    file = tmp_path / "config.yaml"
    file.write_text(json.dumps(config.model_dump(mode="json")), encoding="utf-8")
    code, out = command("score", "--ai")
    assert code == 1 and "german_level" in out


def test_an_unreadable_export_is_explained(command, tmp_path):
    command("draw")
    file = tmp_path / "export.json"
    for content in ("not json", '{"a": 1}'):
        file.write_text(content, encoding="utf-8")
        code, out = command("labels", str(file))
        assert code == 1 and str(file) in out
    code, out = command("labels", str(tmp_path / "missing.json"))
    assert code == 1 and "Cannot read" in out
