import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from jobmarket.config import Config, load_companies, load_config
from jobmarket.models import Job, RawRecord
from jobmarket.sources import SOURCES

REPO = Path(__file__).parent.parent


def test_shipped_config_and_company_list_are_valid():
    config = load_config(REPO / "config" / "config.yaml")
    companies = load_companies(REPO / config.companies_file)
    assert len(companies) >= 10
    assert len({(c.ats, c.slug) for c in companies}) == len(companies)  # no duplicates
    assert not config.sources.arbeitsagentur.enabled  # paused: see decision 0004


def test_bad_settings_are_rejected_with_a_clear_error():
    with pytest.raises(ValidationError, match="max_age_days"):
        Config.model_validate(
            {"search": {"queries": ["x"], "title_keywords": ["x"], "max_age_days": 500}}
        )


def test_title_topics_and_roles_are_given_together():
    with pytest.raises(ValidationError, match="title_topics and title_roles"):
        Config.model_validate(
            {"search": {"queries": ["x"], "title_keywords": ["x"], "title_topics": ["ai"]}}
        )


# Invented or generic titles, one or more per target role, in English and German.
MATCHING = """
Senior Data Engineer (m/w/d) | Dateningenieur:in | Analytics Engineering & BI | DWH Entwickler
Data Analyst | Datenanalystin Vertrieb | Business Intelligence Manager | BI-Developer
Head of Data & Analytics | Data Scientist (all genders) | Werkstudent Data Science
Applied Scientist, Search | Datenwissenschaftler | Machine Learning Engineer | ML Researcher
AI Research Engineer | Senior Software Engineer - AI Platform | KI-Entwickler*in
Entwicklerin für KI-Anwendungen | Praktikum Maschinelles Lernen | Research Intern, Agentic AI
"""
OTHER = """
AI Sales Development Representative | Account Executive | Data Protection Officer
Learning & Development Manager | Maintenance Engineer | Business Analyst | IT-Forensiker
Software Engineer, Database Systems | Structures Analysis Engineer | Product Manager AI
"""


@pytest.mark.parametrize(
    ("title", "expected"),
    [(t.strip(), True) for t in MATCHING.replace("\n", "|").split("|") if t.strip()]
    + [(t.strip(), False) for t in OTHER.replace("\n", "|").split("|") if t.strip()],
)
def test_shipped_titles_cover_the_four_target_roles(title, expected):
    config = load_config(REPO / "config" / "config.yaml")
    assert SOURCES["greenhouse"](None, config).title_matches(title) is expected


@pytest.mark.parametrize(("model", "file"), [(RawRecord, "raw-record"), (Job, "job")])
def test_published_json_schemas_match_the_code(model, file):
    """schemas/*.json are for other tools (e.g. the browser extension). Regenerate with
    `uv run python scripts/export_schemas.py` if this fails."""
    saved = json.loads((REPO / "schemas" / f"{file}.schema.json").read_text(encoding="utf-8"))
    assert saved == model.model_json_schema()
