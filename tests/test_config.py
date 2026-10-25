import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from jobmarket.config import Config, load_companies, load_config
from jobmarket.models import Job, RawRecord

REPO = Path(__file__).parent.parent


def test_shipped_config_and_company_list_are_valid():
    config = load_config(REPO / "config" / "config.yaml")
    companies = load_companies(REPO / config.companies_file)
    assert len(companies) >= 10
    assert len({(c.ats, c.slug) for c in companies}) == len(companies)  # no duplicates


def test_bad_settings_are_rejected_with_a_clear_error():
    with pytest.raises(ValidationError, match="max_age_days"):
        Config.model_validate(
            {"search": {"queries": ["x"], "title_keywords": ["x"], "max_age_days": 500}}
        )


@pytest.mark.parametrize(("model", "file"), [(RawRecord, "raw-record"), (Job, "job")])
def test_published_json_schemas_match_the_code(model, file):
    """schemas/*.json are for other tools (e.g. the browser extension). Regenerate with
    `uv run python scripts/export_schemas.py` if this fails."""
    saved = json.loads((REPO / "schemas" / f"{file}.schema.json").read_text(encoding="utf-8"))
    assert saved == model.model_json_schema()
