"""The keyword baseline and the scorer, on invented ads and labels small enough to check by hand."""

import pytest
from conftest import REPO

from jobmarket.baseline import keyword_facts, keyword_skills, title_role
from jobmarket.config import LearningPathConfig
from jobmarket.facts import AdFacts, facts_from_answer
from jobmarket.gold import GoldAd
from jobmarket.score import (
    F1,
    GERMAN,
    JUNIORS,
    KNOWN_SKILLS,
    PRECISION,
    RECALL,
    ROLE,
    score,
    within_reach,
)
from jobmarket.skills import SkillMap

SKILLS = SkillMap.load(REPO / "config" / "skills.yaml")
RULES = LearningPathConfig()


def facts(must_have: str = "", role="data_engineer", german=False, juniors=False) -> AdFacts:
    """facts("Python, AWS/Azure") requires Python, and AWS or Azure."""
    groups = [group.split("/") for group in must_have.split(", ") if group]
    return AdFacts(
        must_have=groups, nice_to_have=[], role=role, asks_german=german, open_to_juniors=juniors
    )


def run(labels: list[AdFacts], *extractions: list[AdFacts | None], companies=None):
    numbers = [f"ad{i}" for i in range(len(labels))]
    gold = [GoldAd(ad=n, half="first", **label.model_dump()) for n, label in zip(numbers, labels)]  # noqa: B905
    companies = companies or numbers
    return score(
        gold,
        [dict(zip(numbers, found, strict=True)) for found in extractions],
        dict(zip(numbers, companies, strict=True)),
        SKILLS,
        RULES,
    )


# --- Scores --------------------------------------------------------------------------------------


def test_the_scores_are_the_ones_worked_out_by_hand():
    labels = [facts("Python, SQL, AWS/Azure"), facts("Kafka", role=None, german=True)]
    found = [facts("Python, SQL, Docker"), facts("Kafka", german=True, juniors=True)]
    report = run(labels, found)
    (scores,) = report.scores
    # Named: 3 + 1, of which right: 2 + 1. Required: 4 + 1.
    assert scores[PRECISION].value == pytest.approx(3 / 4)
    assert scores[RECALL].value == pytest.approx(3 / 5)
    assert scores[F1].value == pytest.approx(2 * 3 / (4 + 5))
    assert [scores[name].value for name in (ROLE, GERMAN, JUNIORS)] == [0.5, 1, 0.5]
    assert report.missed == [{"AWS": 1, "Azure": 1}] and report.wrong == [{"Docker": 1}]
    assert report.differences == {}


def test_spellings_of_one_skill_are_the_same():
    report = run([facts("PostgreSQL, Data Vault")], [facts("postgres, data-vault")])
    assert report.scores[0][F1].value == 1


def test_an_ad_without_an_answer_is_wrong_everywhere():
    labels = [facts("Python, SQL"), facts("Python, SQL")]
    report = run(labels, [facts("Python, SQL"), None])
    scores = report.scores[0]
    assert (scores[PRECISION].value, scores[RECALL].value) == (1, 0.5)
    assert all(scores[key].value == 0.5 for key in (ROLE, GERMAN, JUNIORS, *KNOWN_SKILLS))
    assert report.no_answer == [1]


def test_naming_no_skill_at_all_has_no_precision():
    scores = run([facts("Python, SQL")], [facts("")]).scores[0]
    assert scores[PRECISION].value is None and scores[PRECISION].low is None
    assert scores[RECALL].value == 0


def test_within_reach_has_three_answers():
    known = ("Python", "SQL")

    def answer(must_have):
        return within_reach(facts(must_have), known, SKILLS, RULES)

    assert answer("Python, Kafka") is True  # 1 of 2
    assert answer("Python, Kafka, Docker") is False  # 1 of 3
    assert answer("python/R, Kafka") is True  # one alternative is enough
    assert answer("Python") is None  # fewer than two must-haves: not a counted job
    assert answer("Python, Machine learning, LLMs/NLP") is None  # broad skills do not count


def test_agreement_on_within_reach_needs_the_same_answer():
    label = facts("Python, Kafka")
    found = [facts("Python, Docker"), facts("Python, Kafka, Docker"), facts("Python")]
    scores = run([label] * 3, found).scores[0]
    assert scores["Python", "SQL"].value == pytest.approx(1 / 3)


def test_intervals_hold_the_score_and_never_change():
    labels = [facts("Python, SQL")] * 12
    found = [facts("Python, SQL")] * 8 + [facts("Python, Java")] * 4
    first, again = run(labels, found), run(labels, found)
    assert first.scores == again.scores
    result = first.scores[0][F1]
    assert 0 < result.low < result.value < result.high < 1
    perfect = run(labels, labels).scores[0][F1]
    assert (perfect.low, perfect.value, perfect.high) == (1, 1, 1)


def test_ads_of_one_company_are_not_independent():
    labels = [facts("Python, SQL")] * 12
    found = [facts("Python, SQL")] * 6 + [facts("Java, Rust")] * 6
    alone = run(labels, found).scores[0][F1]
    together = run(labels, found, companies=["a"] * 3 + ["b"] * 3 + ["c"] * 3 + ["d"] * 3)
    together = together.scores[0][F1]
    assert alone.value == together.value
    assert together.high - together.low > alone.high - alone.low


def test_the_difference_is_measured_on_the_same_samples():
    labels = [facts("Python, SQL")] * 10
    baseline = [facts("Python, SQL, Java, Rust")] * 10
    ai = [facts("Python, SQL")] * 9 + [facts("Python")]
    report = run(labels, baseline, ai)
    f1 = report.differences[F1]
    assert f1.value == pytest.approx(report.scores[1][F1].value - report.scores[0][F1].value)
    assert 0 < f1.low <= f1.value <= f1.high
    same = run(labels, baseline, baseline).differences[F1]
    assert (same.low, same.value, same.high) == (0, 0, 0)


def test_the_ai_answer_is_tidied_as_it_is_stored():
    data = {
        "must_have_skills": [["python"], ["AWS", "Amazon Web Services"], ["Kafka"]],
        "nice_to_have_skills": ["dbt", "Python"],
        "role": "analytics_engineer",
        "seniority": "junior",
        "years_experience_min": None,
        "german_level": "good",
    }
    text = "You know Python, AWS and ideally dbt."
    assert facts_from_answer(data, text, SKILLS) == AdFacts(
        must_have=[["Python"], ["AWS"]],  # Kafka is not in the ad
        nice_to_have=["dbt"],
        role="data_engineer",
        asks_german=True,
        open_to_juniors=True,
    )


# --- The keyword baseline ------------------------------------------------------------------------


def test_every_skill_the_ad_names_is_a_must_have():
    ad = "Our stack: Kafka. You know Python, Amazon Web Services or Azure. Ideally Power BI."
    found = keyword_facts("Data Engineer", ad, SKILLS)
    assert found.must_have == [["Kafka"], ["Python"], ["AWS"], ["Azure"], ["Power BI"]]
    assert found.nice_to_have == []


@pytest.mark.parametrize(
    ("text", "skills"),
    [
        ("We go further than the rest and spark ideas. You excel at it.", []),
        ("After the Go-Live we plan the go-to-market. Send your CV to our R&D team.", []),
        ("Go, REST APIs, R, Excel and Spark", ["Go", "REST APIs", "R", "Excel", "Spark"]),
        ("PYTHON, docker, k8s, golang", ["Python", "Docker", "Kubernetes", "Go"]),
        ("JavaScript and C++", ["JavaScript", "C++"]),
    ],
)
def test_everyday_words_are_not_skills(text, skills):
    assert keyword_skills(text, SKILLS) == skills


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Senior Data Engineer (m/w/d)", "data_engineer"),
        ("Data & Analytics Engineer", "data_engineer"),
        ("Dateningenieur", "data_engineer"),
        ("Datenanalyst (w/m/d)", "data_analyst"),
        ("BI Developer", "data_analyst"),
        ("Data Scientist, Pricing", "data_scientist"),
        ("Machine Learning Engineer", "ai_ml_engineer"),
        ("KI-Entwickler", "ai_ml_engineer"),
        ("Product Manager", None),
        ("Mainframe Developer", None),
    ],
)
def test_the_role_comes_from_the_title(title, role):
    assert title_role(title) == role


@pytest.mark.parametrize(
    ("text", "german"),
    [
        ("Sehr gute Deutschkenntnisse in Wort und Schrift", True),
        ("Fluent in English and German", True),
        ("German (B2) required", True),
        ("Du beherrschst die deutsche und englische Sprache", True),
        ("Fluent English; German is a plus", False),
        ("Deutsch ist von Vorteil", False),
        ("We are a German company with a team in Berlin", False),
        ("Wir suchen dich in ganz Deutschland", False),
    ],
)
def test_german_is_found_where_it_is_needed(text, german):
    assert keyword_facts("Data Engineer", text, SKILLS).asks_german is german


@pytest.mark.parametrize(
    ("title", "text", "juniors"),
    [
        ("Junior Data Engineer", "", True),
        ("Werkstudent Data Analytics", "", True),
        ("Data Engineer", "1-2 years of experience", True),
        ("Data Engineer", "mindestens ein Jahr Berufserfahrung", True),
        ("Data Engineer", "3+ years of experience", False),
        ("Data Engineer", "11 years of experience", False),
        ("International Data Lead", "a one year contract", False),
    ],
)
def test_juniors_are_found_in_the_title_or_the_years(title, text, juniors):
    assert keyword_facts(title, text, SKILLS).open_to_juniors is juniors
