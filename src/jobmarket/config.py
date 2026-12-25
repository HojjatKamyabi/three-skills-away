"""Settings, read from one YAML file (``config/config.yaml``) and checked by Pydantic."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from jobmarket.fields import FieldSpec, select_fields

DEFAULT_CONFIG = Path("config/config.yaml")

# Where each provider's OpenAI-compatible API lives. "custom" needs its own base_url.
PROVIDER_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
}


class SearchConfig(BaseModel):
    queries: list[str] = Field(min_length=1)
    # A title matches if it has one of the keywords, or one of the topics and one of the roles.
    title_keywords: list[str] = Field(min_length=1)
    title_topics: list[str] = []
    title_roles: list[str] = []
    location: str | None = None
    radius_km: int = Field(default=25, ge=0, le=200)
    max_age_days: int = Field(default=7, ge=1, le=100)
    max_jobs_per_source: int = Field(default=1000, ge=1)

    @model_validator(mode="after")
    def _topics_need_roles(self) -> SearchConfig:
        if bool(self.title_topics) != bool(self.title_roles):
            raise ValueError("give title_topics and title_roles together, or neither")
        return self


class SourceSwitch(BaseModel):
    enabled: bool = True


class ArbeitnowSwitch(SourceSwitch):
    max_pages: int = Field(default=40, ge=1, le=100)
    page_delay_s: float = Field(default=3.0, ge=0)  # pause between two pages


class SourcesConfig(BaseModel):
    arbeitsagentur: SourceSwitch = SourceSwitch()
    arbeitnow: ArbeitnowSwitch = ArbeitnowSwitch()
    greenhouse: SourceSwitch = SourceSwitch()
    ashby: SourceSwitch = SourceSwitch()
    lever: SourceSwitch = SourceSwitch()
    personio: SourceSwitch = SourceSwitch()


class StorageConfig(BaseModel):
    raw_dir: Path = Path("data/raw")
    database: Path = Path("data/jobs.duckdb")


class LlmConfig(BaseModel):
    provider: Literal["openrouter", "openai", "ollama", "custom"] = "openrouter"
    model: str = "openai/gpt-oss-20b:free"
    base_url: str | None = None  # required for provider "custom", optional override otherwise
    api_key_env: str = "LLM_API_KEY"
    temperature: float = Field(default=0.0, ge=0, le=2)
    structured_output: bool = True  # send the answer format as a JSON Schema
    delay_s: float = Field(default=0.0, ge=0)  # pause between two LLM calls
    max_input_chars: int | None = Field(default=None, ge=1000)  # None = send the whole ad
    fields: list[str] = ["must_have_skills", "nice_to_have_skills", "role", "seniority"]
    custom_fields: list[FieldSpec] = []
    prompt_file: Path = Path("prompts/extract.md")
    skills_file: Path = Path("config/skills.yaml")
    cache_dir: Path = Path("data/llm_cache")

    @model_validator(mode="after")
    def _check(self) -> LlmConfig:
        if self.provider == "custom" and not self.base_url:
            raise ValueError('provider "custom" needs a base_url')
        select_fields(self.fields, self.custom_fields)  # raises on unknown or duplicate names
        return self

    @property
    def url(self) -> str:
        return self.base_url or PROVIDER_URLS[self.provider]

    def selected_fields(self) -> list[FieldSpec]:
        return select_fields(self.fields, self.custom_fields)


class LearningPathConfig(BaseModel):
    """What counts for the learning path (docs/learning-path.md)."""

    within_reach: float = Field(default=0.5, gt=0, le=1)  # share of the must-haves to know
    max_age_days: int = Field(default=90, ge=1)  # only jobs first seen in this many days count
    min_must_haves: int = Field(default=2, ge=1)  # a job that names fewer is not counted
    min_jobs: int = Field(default=50, ge=1)  # a role with fewer counted jobs gets no figures


class GoldConfig(BaseModel):
    """Where the hand-labelled ads are kept (docs/gold-set.md)."""

    folder: Path = Path("data/gold")  # the drawn ads with their texts: never published
    labels_file: Path = Path("gold/gold_set.jsonl")  # labels and ad numbers only
    setup_file: Path = Path("config/labelling.xml")  # the labelling screen


class Config(BaseModel):
    search: SearchConfig
    sources: SourcesConfig = SourcesConfig()
    companies_file: Path = Path("config/companies.yaml")
    request_delay_s: float = Field(default=1.0, ge=0)
    storage: StorageConfig = StorageConfig()
    llm: LlmConfig = LlmConfig()
    learning_path: LearningPathConfig = LearningPathConfig()
    gold: GoldConfig = GoldConfig()


class Company(BaseModel):
    name: str
    ats: Literal["greenhouse", "ashby", "lever", "personio"]
    slug: str


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    with open(path, encoding="utf-8") as file:
        return Config.model_validate(yaml.safe_load(file))


def load_companies(path: Path) -> list[Company]:
    with open(path, encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}
    return [Company.model_validate(item) for item in data.get("companies", [])]
