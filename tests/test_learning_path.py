"""The learning path on a handful of invented jobs, small enough to check by hand."""

import json
import random
from datetime import datetime, timedelta, timezone

import pytest
from conftest import REPO

from jobmarket.cli import main
from jobmarket.config import LearningPathConfig
from jobmarket.extract import save
from jobmarket.fields import TARGET_ROLES
from jobmarket.learning_path import (
    CountedJob,
    NotCounted,
    Step,
    asks_german,
    counted_jobs,
    learning_path,
    per_100,
)
from jobmarket.models import Job
from jobmarket.skills import SkillMap
from jobmarket.store import Store

SKILLS = SkillMap.load(REPO / "config" / "skills.yaml")
FEW = LearningPathConfig(min_jobs=1)


def job(must_have: str, role="data_engineer", **facts) -> CountedJob:
    """job("Python, AWS/Azure") requires Python, and AWS or Azure."""
    groups = tuple(frozenset(group.split("/")) for group in must_have.split(", "))
    return CountedJob(role=role, must_have=groups, **facts)


# Someone who knows Python and SQL has the first job within reach (2 of 2). The second needs one
# more of its four, the third one more too. Docker is the only skill that brings both.
JOBS = [
    job("Python, SQL"),
    job("Python, Docker, Kubernetes, Terraform"),
    job("SQL, Docker, Airflow, Kafka"),
    job("Kafka, Java, Scala, Flink"),
]


def path(known, jobs=JOBS, rules=FEW, role="data_engineer"):
    return learning_path(role, known, jobs, SKILLS, rules)


def steps(known, jobs=JOBS, rules=FEW):
    return [(step.skill, step.within_reach) for step in path(known, jobs, rules).figures.steps]


def test_the_path_is_the_one_worked_out_by_hand():
    answer = path(["Python", "SQL"])
    assert (answer.basis, answer.figures.within_reach) == (4, 1)
    # Docker brings two jobs. After that no single skill brings the last one: it needs two of its
    # four. Kafka is worth most (a quarter of two jobs), and Flink is first in the alphabet.
    assert answer.figures.steps == (Step("Docker", 3), Step("Kafka", 3), Step("Flink", 4))


def test_without_known_skills_the_path_starts_with_what_opens_most_jobs():
    answer = path([])
    assert answer.known == () and answer.figures.within_reach == 0
    # Python or SQL alone is half of the first job. They also tie on the share of must-haves
    # (1/2 + 1/4), so the alphabet decides. Docker then brings the second job. The third needs one
    # more: SQL, Airflow or Kafka. SQL is worth most, because the first job asks for it too.
    assert answer.figures.steps == (Step("Python", 1), Step("Docker", 2), Step("SQL", 3))


def test_one_of_several_alternatives_is_enough():
    jobs = [job("AWS/Azure/GCP, Python, Kafka, Java")]
    assert path(["Azure"], jobs).figures.within_reach == 0  # 1 of 4
    assert path(["Azure", "AWS", "GCP"], jobs).figures.within_reach == 0  # still 1 of 4
    assert path(["Azure", "Python"], jobs).figures.within_reach == 1
    # Azure meets the group, so AWS is not suggested any more.
    assert steps(["Azure"], jobs) == [("Java", 1)]


def test_nothing_is_suggested_when_every_job_is_within_reach():
    figures = path(["Python", "SQL"], JOBS[:1]).figures
    assert (figures.within_reach, figures.steps) == (1, ())


def test_the_path_ends_early_when_everything_is_within_reach():
    assert steps(["Python", "SQL"], JOBS[:3]) == [("Docker", 3)]


def test_the_order_of_jobs_and_skills_does_not_matter():
    jobs = [job("A, B, C"), job("C, B, A"), job("D, E, F"), job("F, D, E"), job("H, B, G")]
    expected = path(["SQL", "A"], jobs).figures
    for seed in range(20):
        shuffled = random.Random(seed).sample(jobs, len(jobs))
        assert path(["A", "SQL"] if seed % 2 else ["SQL", "A"], shuffled).figures == expected


def by_the_spec(jobs, known: set, share: tuple[int, int]) -> list[tuple[str, int]]:
    """The rule as the spec writes it: try every skill and count again."""
    from fractions import Fraction

    def met(job, known):
        return sum(bool(group & known) for group in job.must_have)

    def reach(known):
        return sum(share[1] * met(j, known) >= share[0] * len(j.must_have) for j in jobs)

    def average(known):
        return sum(Fraction(met(j, known), len(j.must_have)) for j in jobs) / len(jobs)

    result = []
    while len(result) < 3 and reach(known) < len(jobs):
        candidates = sorted({s for j in jobs for group in j.must_have for s in group} - known)
        best = max(candidates, key=lambda s: (reach(known | {s}), average(known | {s})))
        known = known | {best}
        result.append((best, reach(known)))
    return result


@pytest.mark.parametrize("share", [(1, 2), (2, 5), (3, 5), (11, 20), (1, 1)])
def test_the_fast_way_gives_the_same_answer_as_the_rule_in_the_spec(share):
    rules = LearningPathConfig(min_jobs=1, within_reach=share[0] / share[1])
    for seed in range(60):
        rng = random.Random(seed)
        names = [f"S{n:02}" for n in range(rng.randint(4, 14))]
        jobs = [
            CountedJob("data_engineer", tuple(dict.fromkeys(
                frozenset(rng.sample(names, rng.choice([1, 1, 1, 2, 3])))
                for _ in range(rng.randint(2, 20))
            )))
            for _ in range(rng.randint(1, 12))
        ]  # fmt: skip
        known = {n for n in rng.sample(names, 2) if any(n in g for j in jobs for g in j.must_have)}
        assert steps(sorted(known), jobs, rules) == by_the_spec(jobs, known, share)


def test_the_share_is_exact():
    names = [f"S{n:02}" for n in range(25)]
    rules = LearningPathConfig(min_jobs=1, within_reach=0.56)
    assert 0.56 * 25 > 14  # the rounding error that would ask for a 15th skill
    assert path(names[:13], [job(", ".join(names))], rules).figures.within_reach == 0
    assert path(names[:14], [job(", ".join(names))], rules).figures.within_reach == 1


def test_only_jobs_of_the_target_role_are_used():
    jobs = [*JOBS, job("Excel, SQL", role="data_analyst", asks_german=True)]
    assert path(["SQL"], jobs).basis == 4 and path(["SQL"], jobs).figures.asks_german == 0
    assert path(["SQL"], jobs, role="data_analyst").figures.within_reach == 1
    with pytest.raises(ValueError, match="unknown target role"):
        path([], role="data engineer")


def test_a_role_with_too_few_jobs_gets_no_figures():
    rules = LearningPathConfig(min_jobs=5)
    answer = path(["Python"], rules=rules)
    assert (answer.basis, answer.figures) == (4, None)
    assert path(["Python"], [*JOBS, JOBS[0]], rules).figures is not None  # 5 are enough
    assert path(["Python"], []).figures is None


def test_skills_that_do_not_count_are_named_with_the_reason():
    answer = path(["postgres", "py-spark", "ML", "Pyhton", "Rust", "kafka", "Kafka", " ", "java"])
    assert answer.known == ("Kafka", "Java")
    assert answer.not_counted == (
        NotCounted("PostgreSQL", "not asked for"),
        NotCounted("Spark", "not asked for"),
        NotCounted("Machine learning", "broad"),
        NotCounted("Pyhton", "unknown"),
        NotCounted("Rust", "not asked for"),
    )


def test_a_skill_outside_the_skill_list_counts_if_the_jobs_ask_for_it():
    jobs = [job("Data Vault, SQL, Python")]
    answer = path(["data-vault", "sql"], jobs)
    assert answer.known == ("Data Vault", "SQL") and answer.figures.within_reach == 1


def test_the_facts_about_the_jobs_are_counted():
    jobs = [
        job("A, B", asks_german=True, language="german", open_to_juniors=True),
        job("A, B", asks_german=True, language="english", broad=frozenset({"LLMs"})),
        job("A, B", asks_german=None, language="german", broad=frozenset({"NLP", "LLMs"})),
        job("A, B", asks_german=False, language="german"),  # says that German is not needed
        job("A, B", asks_german=None, language="english", broad=frozenset({"Deep learning"})),
    ]
    figures = path([], jobs).figures
    assert (figures.asks_german, figures.german_not_mentioned) == (2, 1)
    assert figures.open_to_juniors == 1
    assert figures.broad == (("LLMs", 2), ("Deep learning", 1), ("NLP", 1))


def test_per_100_never_rounds_to_none_or_all():
    assert [per_100(n, 400) for n in (0, 1, 2, 6, 200, 399, 400)] == [0, 1, 1, 2, 50, 99, 100]


# --- From the database ---------------------------------------------------------------------------

NOW = datetime(2026, 12, 22, 12)
FACTS = {
    "must_have_skills": [["Python"], ["SQL"]],
    "nice_to_have_skills": [],
    "role": "data_engineer",
    "seniority": "unknown",
    "years_experience_min": None,
    "german_level": "unknown",
    "ad_language": "english",
}


@pytest.fixture
def add(config):
    """A function that stores one job and, unless facts is None, what the AI said about it."""
    with Store(config.storage.database) as store:
        numbers = iter(range(1, 1000))

        def add_job(facts=None, days_ago=1, now=NOW, unread=False, without=()):
            n = next(numbers)
            answer = {k: v for k, v in {**FACTS, **(facts or {})}.items() if k not in without}
            named = answer.get("must_have_skills", []) + [answer.get("nice_to_have_skills", [])]
            text = ", ".join(skill for group in named for skill in group)
            ad = Job(source="t", source_id=str(n), title=f"Job {n}", company="c", description=text)
            store.save_jobs([ad], "run", now - timedelta(days=days_ago))
            if not unread:
                entry = {"key": str(n), "data": answer, "created_at": now.isoformat()}
                save(store, ad.uid, entry, config.llm, "hash", SKILLS, text)

        add_job.store = store
        yield add_job


def count(add, rules=LearningPathConfig()):  # noqa: B008
    return counted_jobs(add.store, SKILLS, rules, NOW)


def test_only_counted_jobs_come_out_of_the_database(add):
    add()
    add({"role": "analytics_engineer"}, days_ago=90)
    add({"role": "software_engineer"})
    add(days_ago=91)
    add({"must_have_skills": [["Python"], ["Machine learning"], ["LLM"]]})  # one is left
    add({"must_have_skills": [["Python"], ["python"]], "nice_to_have_skills": ["SQL", "dbt"]})
    add(unread=True)
    add(without=["german_level"])
    jobs, left_out = count(add)
    assert [job.role for job in jobs] == ["data_engineer"] * 2
    assert left_out == {
        "not one of the four target roles": 1,
        "first seen more than 90 days ago": 1,
        "fewer than 2 must-have skills": 2,
        "not read by the AI yet": 1,
        "read by the AI without all the fields the path needs": 1,
    }
    rules = LearningPathConfig(max_age_days=100, min_must_haves=1)
    assert len(count(add, rules)[0]) == 5


def test_broad_skills_are_kept_apart(add):
    add({"must_have_skills": [["Python"], ["Machine learning"], ["RAG", "LLMs"], ["SQL", "R"]]})
    (job,), _ = count(add)
    assert job.must_have == (frozenset({"Python"}), frozenset({"RAG"}), frozenset({"SQL", "R"}))
    assert job.broad == {"Machine learning", "LLMs"}


def test_spellings_outside_the_skill_list_are_one_skill(add):
    for name in ("Data Vault", "data vault", "Data Vault"):
        add({"must_have_skills": [["Python"], [name]]})
    add({"must_have_skills": [["Data-Vault"], ["data vault"], ["SQL"]]})  # one requirement twice
    jobs, _ = count(add)
    assert {name for job in jobs for group in job.must_have for name in group} == {
        "Python", "SQL", "Data Vault",
    }  # fmt: skip
    assert len(jobs[-1].must_have) == 2


@pytest.mark.parametrize(
    ("facts", "german", "junior"),
    [
        ({}, None, False),
        ({"german_level": "basic"}, True, False),
        ({"german_level": "none"}, False, False),
        ({"german_level": None}, None, False),
        ({"seniority": "junior"}, None, True),
        ({"seniority": "working_student", "years_experience_min": 2}, None, True),
        ({"contract_type": "internship"}, None, True),
        ({"years_experience_min": 1}, None, True),
        ({"years_experience_min": 0}, None, True),
        ({"years_experience_min": 2, "seniority": "mid"}, None, False),
    ],
)
def test_german_and_juniors_are_read_from_the_extracted_fields(add, facts, german, junior):
    add(facts)
    (job,), _ = count(add)
    assert (job.asks_german, job.open_to_juniors) == (german, junior)
    assert asks_german("native") is True


# --- The command ---------------------------------------------------------------------------------


@pytest.fixture
def path_command(config, add, tmp_path, capsys):
    """A function that runs `jobmarket path` on the jobs added so far and returns its output."""

    def run(*args: str, min_jobs=4) -> str:
        rules = LearningPathConfig(min_jobs=min_jobs)
        file = tmp_path / "config.yaml"
        settings = config.model_copy(update={"learning_path": rules}).model_dump(mode="json")
        file.write_text(json.dumps(settings), encoding="utf-8")  # JSON is YAML too
        add.store.close()
        capsys.readouterr()
        assert main(["--config", str(file), "path", *args]) == 0
        return capsys.readouterr().out

    return run


def test_the_command_prints_the_answer(add, path_command):
    today = datetime.now(timezone.utc).replace(tzinfo=None)
    for must_have in JOBS:
        groups = [sorted(group) for group in must_have.must_have]
        add({"must_have_skills": [*groups, ["NLP"]], "german_level": "good"}, now=today)
    out = path_command("--role", "data-engineer", "--know", "python, sql,ML,Pyhton,Rust")
    lines = [line.split() for line in out.splitlines()]
    assert "Data engineer, known skills: Python, SQL" in out and "Based on 4 jobs" in out
    assert ["now", "25", "of", "100"] in lines
    assert ["1.", "Docker", "75", "of", "100", "+2", "jobs"] in lines
    assert ["2.", "Kafka", "75", "of", "100", "none", "on", "its", "own"] in lines
    assert ["3.", "Flink", "100", "of", "100", "+1", "job"] in lines
    assert "All of these jobs are within reach then." in out
    assert "100 of 100 ask for German" in out and "NLP (100)" in out
    assert "Machine learning: too broad" in out and "Pyhton: not a skill we know" in out
    assert "Rust: no data engineer job here requires it" in out


def test_the_command_gives_no_figures_for_too_few_jobs(add, path_command):
    today = datetime.now(timezone.utc).replace(tzinfo=None)
    add(now=today)
    add(now=today, unread=True)
    out = path_command("--role", "data-engineer", "--know", "python")
    assert "Not enough jobs yet for data engineer: 1 counted jobs, at least 4 are needed." in out
    assert "1  not read by the AI yet" in out and "of 100" not in out


def test_every_target_role_can_be_asked_for(path_command, add):
    from jobmarket.cli import ROLE_NAMES

    assert ROLE_NAMES.keys() == TARGET_ROLES.keys()
    assert "Not enough jobs yet for AI/ML engineer: 0" in path_command("--role", "ai-ml-engineer")
