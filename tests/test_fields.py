"""Field library, custom fields, answer schema, skill names and input shortening."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from jobmarket.config import LlmConfig
from jobmarket.extract import fit_text
from jobmarket.fields import (
    LIBRARY,
    TARGET_ROLES,
    FieldSpec,
    answer_model,
    clean_answer,
    select_fields,
    target_role,
)
from jobmarket.skills import Skill, SkillMap, phrases

REPO = Path(__file__).parent.parent


def test_answer_schema_requires_every_field_and_nothing_else():
    fields = select_fields(
        ["technical_skills", "must_have_skills", "role", "years_experience_min"],
        [FieldSpec(name="team_size", type="integer", description="Size of the team.")],
    )
    schema = answer_model(fields).model_json_schema()
    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == sorted(f.name for f in fields)
    props = schema["properties"]
    assert props["technical_skills"]["type"] == "array"
    assert props["must_have_skills"]["items"] == {"type": "array", "items": {"type": "string"}}
    assert {"type": "null"} in props["role"]["anyOf"]  # null = "not mentioned"
    assert "data_engineer" in props["role"]["anyOf"][0]["enum"]
    assert props["team_size"]["description"] == "Size of the team."


@pytest.mark.parametrize(
    ("field", "raw", "clean"),
    [
        ("role", "Data Engineer", "data_engineer"),
        ("role", "astronaut", None),
        ("seniority", "Senior", "senior"),
        ("technical_skills", "Python, SQL, python", ["Python", "SQL"]),
        ("technical_skills", None, []),
        ("must_have_skills", [["Python"], ["AWS", "Azure", "aws"]], [["Python"], ["AWS", "Azure"]]),
        ("must_have_skills", ["Python", ["AWS"], [], None], [["Python"], ["AWS"]]),
        ("must_have_skills", "Python, SQL", [["Python"], ["SQL"]]),
        ("must_have_skills", None, []),
        ("ad_language", "German", "german"),
        ("salary_min_eur_year", "75,000 €", 75000.0),
        ("years_experience_min", "3", 3),
        ("years_experience_min", "three", None),
        ("visa_sponsorship", "yes", True),
        ("visa_sponsorship", None, None),
    ],
)
def test_answers_are_cleaned_to_the_field_type(field, raw, clean):
    assert LIBRARY[field].clean(raw) == clean


def test_clean_answer_keeps_only_configured_fields():
    fields = select_fields(["role"], [])
    assert clean_answer({"role": "ML Engineer", "extra": 1}, fields) == {"role": "ml_engineer"}


def test_config_rejects_mistakes_early():
    with pytest.raises(ValidationError, match="unknown field"):
        LlmConfig(fields=["technical_skilz"])
    with pytest.raises(ValidationError, match="choices"):
        FieldSpec(name="x", type="choice", description="no choices given")
    with pytest.raises(ValidationError, match="base_url"):
        LlmConfig(provider="custom")


def test_switching_provider_is_one_setting():
    assert LlmConfig(provider="openrouter").url == "https://openrouter.ai/api/v1"
    assert LlmConfig(provider="ollama").url == "http://localhost:11434/v1"
    assert LlmConfig(provider="custom", base_url="http://my-server/v1").url == "http://my-server/v1"


def test_skill_names_are_mapped_to_one_spelling():
    skills = SkillMap.load(REPO / "config" / "skills.yaml")  # also checks for conflicts
    assert skills.normalise(["py-spark", "Apache Spark", "Postgres", "k8s", "Foo Tool"]) == [
        "Spark", "PostgreSQL", "Kubernetes", "Foo Tool",
    ]  # fmt: skip
    assert skills.is_known("scikit learn") and not skills.is_known("Foo Tool")


def test_broad_skills_are_marked_in_the_skill_list():
    skills = SkillMap.load(REPO / "config" / "skills.yaml")
    assert skills.broad == {
        "Machine learning", "Deep learning", "LLMs", "NLP", "Computer vision",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("name", "text", "found"),
    [
        ("PySpark", "Erfahrung mit Apache Spark", True),  # another spelling of the same skill
        ("Machine Learning", "Kenntnisse in maschinellem Lernen", True),
        ("CI/CD", "pipelines (CI / CD)", True),
        ("SQL", "SQL-Kenntnisse", True),
        ("Foo Tool", "You use foo-tool daily.", True),  # not in the list, but in the ad
        ("Java", "JavaScript and TypeScript", False),
        ("C++", "C and C#", False),
        ("R", "our R&D team", False),
        ("", "any text", False),
    ],
)
def test_a_skill_is_looked_up_in_the_ad(name, text, found):
    skills = SkillMap.load(REPO / "config" / "skills.yaml")
    assert skills.occurs(name, phrases(text)) is found


def test_every_role_has_at_most_one_target_role():
    assert target_role("analytics_engineer") == "data_engineer"
    for role in ("ml_engineer", "ai_engineer", "mlops_engineer", "ai_researcher"):
        assert target_role(role) == "ai_ml_engineer"
    assert (target_role("data_analyst"), target_role("data_scientist")) == (
        "data_analyst", "data_scientist",
    )  # fmt: skip
    assert target_role("software_engineer") is target_role("other") is target_role(None) is None
    counted = [role for roles in TARGET_ROLES.values() for role in roles]
    assert len(counted) == len(set(counted)) and set(counted) < set(LIBRARY["role"].choices)


def test_conflicting_aliases_are_reported():
    with pytest.raises(ValueError, match="both"):
        SkillMap([Skill(name="A", aliases=["x"]), Skill(name="B", aliases=["X"])])


def test_fit_text_keeps_requirements_when_shortening():
    intro = "Über uns. " * 300
    ad = intro + "Ihr Profil: Python, SQL und Spark. " + "Benefits. " * 300
    short = fit_text(ad, 1200)
    assert len(short) <= 1200
    assert short.startswith("Über uns.")
    assert "Ihr Profil: Python, SQL und Spark." in short
    assert fit_text("short ad", 1200) == "short ad"
    assert fit_text("x" * 5000, None) == "x" * 5000
