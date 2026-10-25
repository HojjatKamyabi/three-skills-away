"""Settings, read from one YAML file (``config/config.yaml``) and checked by Pydantic."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

DEFAULT_CONFIG = Path("config/config.yaml")


class SearchConfig(BaseModel):
    queries: list[str] = Field(min_length=1)
    title_keywords: list[str] = Field(min_length=1)
    location: str | None = None
    radius_km: int = Field(default=25, ge=0, le=200)
    max_age_days: int = Field(default=7, ge=1, le=100)
    max_jobs_per_source: int = Field(default=100, ge=1)


class SourceSwitch(BaseModel):
    enabled: bool = True


class ArbeitnowSwitch(SourceSwitch):
    max_pages: int = Field(default=5, ge=1, le=50)


class SourcesConfig(BaseModel):
    arbeitsagentur: SourceSwitch = SourceSwitch()
    arbeitnow: ArbeitnowSwitch = ArbeitnowSwitch()
    greenhouse: SourceSwitch = SourceSwitch()
    ashby: SourceSwitch = SourceSwitch()
    personio: SourceSwitch = SourceSwitch()


class StorageConfig(BaseModel):
    raw_dir: Path = Path("data/raw")
    database: Path = Path("data/jobs.duckdb")


class LlmConfig(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "openai/gpt-oss-20b:free"
    api_key_env: str = "LLM_API_KEY"


class Config(BaseModel):
    search: SearchConfig
    sources: SourcesConfig = SourcesConfig()
    companies_file: Path = Path("config/companies.yaml")
    request_delay_s: float = Field(default=1.0, ge=0)
    storage: StorageConfig = StorageConfig()
    llm: LlmConfig = LlmConfig()


class Company(BaseModel):
    name: str
    ats: Literal["greenhouse", "ashby", "personio"]
    slug: str


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    with open(path, encoding="utf-8") as file:
        return Config.model_validate(yaml.safe_load(file))


def load_companies(path: Path) -> list[Company]:
    with open(path, encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}
    return [Company.model_validate(item) for item in data.get("companies", [])]
