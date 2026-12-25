"""What the LLM extracts from each ad: a library of ready-made fields plus your own.

Each field has a name, a type and a one-line description that is shown to the model. From the
chosen fields we build (1) the list in the prompt, (2) a Pydantic model whose JSON Schema is
sent as the required answer format, and (3) a cleaner that turns the model's answer into tidy
values. See docs/extraction.md for how to add a field.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

FieldType = Literal["text", "number", "integer", "boolean", "list", "groups", "choice"]


def clean_list(value: Any) -> list[str]:
    """Texts without blanks and duplicates; a comma-separated text counts as a list."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return []
    items, seen = [], set()
    for item in value:
        text = str(item).strip() if item is not None else ""
        if text and text.lower() not in seen:
            seen.add(text.lower())
            items.append(text)
    return items


class FieldSpec(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: FieldType
    description: str = Field(min_length=5)
    choices: list[str] | None = None

    @model_validator(mode="after")
    def _choices_only_for_choice(self) -> FieldSpec:
        if (self.type == "choice") != bool(self.choices):
            raise ValueError(f"field '{self.name}': give `choices` if and only if type is choice")
        return self

    def python_type(self) -> Any:
        if self.type == "list":
            return list[str]
        if self.type == "groups":
            return list[list[str]]
        if self.type == "choice":
            return Literal[tuple(self.choices)] | None  # type: ignore[valid-type]
        base = {"text": str, "number": float, "integer": int, "boolean": bool}[self.type]
        return base | None

    def prompt_line(self) -> str:
        kind = {"choice": f"one of: {', '.join(self.choices or [])}", "groups": "list of lists"}
        kind = kind.get(self.type, self.type)
        return f"- {self.name} ({kind}): {self.description}"

    def clean(self, value: Any) -> Any:
        """Make a model's answer fit this field; anything unusable becomes null / []."""
        if self.type == "list":
            return clean_list(value)
        if self.type == "groups":  # a text next to the inner lists is a group of its own
            if not isinstance(value, list):
                value = clean_list(value)
            groups = [clean_list(g if isinstance(g, list) else [g]) for g in value]
            return [g for g in groups if g]
        if value is None or value == "":
            return None
        if self.type == "choice":
            key = re.sub(r"[\s-]+", "_", str(value).strip().lower())
            return key if key in self.choices else None
        if self.type == "boolean":
            if isinstance(value, bool):
                return value
            return {"true": True, "yes": True, "false": False, "no": False}.get(str(value).lower())
        if self.type in ("number", "integer"):
            try:
                number = float(str(value).replace(",", "").replace("€", "").strip())
            except ValueError:
                return None
            return int(number) if self.type == "integer" else number
        return str(value).strip()


LEVELS = ["none", "basic", "good", "fluent", "native", "unknown"]

LIBRARY: dict[str, FieldSpec] = {
    spec.name: spec
    for spec in [
        FieldSpec(
            name="must_have_skills",
            type="groups",
            description="Technical skills the ad requires: programming languages, frameworks, "
            "databases, cloud platforms, tools and methods. One inner list per requirement. "
            "Skills of which one is enough share an inner list: 'Python and SQL' is "
            '[["Python"], ["SQL"]], but \'AWS, Azure or GCP\' and \'a cloud such as AWS or '
            "Azure' are one inner list each. Leave out skills that only appear in the tasks or "
            "the company's tech stack, soft skills, spoken languages and degrees.",
        ),
        FieldSpec(
            name="nice_to_have_skills",
            type="list",
            description="Technical skills the ad welcomes but does not require, marked by words "
            "such as 'ideally', 'nice to have', 'a plus', 'idealerweise', 'von Vorteil' or "
            "'wünschenswert'.",
        ),
        FieldSpec(
            name="technical_skills",
            type="list",
            description="Technical skills the job asks for: programming languages, frameworks, "
            "databases, cloud platforms and tools (e.g. Python, SQL, Spark, AWS, dbt). "
            "Short names only, no soft skills.",
        ),
        FieldSpec(
            name="soft_skills",
            type="list",
            description="Non-technical skills the job asks for (e.g. communication, teamwork).",
        ),
        FieldSpec(
            name="role",
            type="choice",
            description="The closest role category for this job, judged by its tasks and not "
            "only by its title. data_analyst includes business intelligence; ai_researcher is "
            "research on machine learning or AI; other is any job whose main work is not data, "
            "AI or software.",
            choices=[
                "data_engineer",
                "analytics_engineer",
                "ml_engineer",
                "ai_engineer",
                "mlops_engineer",
                "data_scientist",
                "ai_researcher",
                "data_analyst",
                "software_engineer",
                "other",
            ],
        ),  # fmt: skip
        FieldSpec(
            name="seniority",
            type="choice",
            description="Seniority level of the job.",
            choices=[
                "intern",
                "working_student",
                "junior",
                "mid",
                "senior",
                "lead",
                "principal",
                "manager",
                "unknown",
            ],
        ),  # fmt: skip
        FieldSpec(
            name="years_experience_min",
            type="integer",
            description="Minimum years of professional experience required, if stated.",
        ),
        FieldSpec(
            name="education_level",
            type="choice",
            description="Minimum education required.",
            choices=["none", "vocational", "bachelor", "master", "phd", "unknown"],
        ),
        FieldSpec(
            name="ad_language",
            type="choice",
            description="The language most of the ad's text is written in.",
            choices=["german", "english", "other"],
        ),
        FieldSpec(
            name="german_level",
            type="choice",
            description="German language level required (none = German is not needed).",
            choices=LEVELS,
        ),
        FieldSpec(
            name="english_level",
            type="choice",
            description="English language level required (none = English is not needed).",
            choices=LEVELS,
        ),
        FieldSpec(
            name="remote_policy",
            type="choice",
            description="Where the work happens.",
            choices=["onsite", "hybrid", "remote", "unknown"],
        ),
        FieldSpec(
            name="contract_type",
            type="choice",
            description="Type of contract.",
            choices=[
                "permanent",
                "fixed_term",
                "freelance",
                "internship",
                "working_student",
                "unknown",
            ],
        ),  # fmt: skip
        FieldSpec(
            name="salary_min_eur_year",
            type="number",
            description="Lowest gross yearly salary in EUR, only if the ad states a salary "
            "(convert monthly amounts to yearly by multiplying by 12).",
        ),
        FieldSpec(
            name="salary_max_eur_year",
            type="number",
            description="Highest gross yearly salary in EUR, only if the ad states a salary.",
        ),
        FieldSpec(
            name="visa_sponsorship",
            type="boolean",
            description="true if the ad says it sponsors work visas or relocation from outside "
            "the EU, false if it says it does not, null if not mentioned.",
        ),
    ]
}

# The four target roles a job seeker can choose, and the extracted roles that count as each.
TARGET_ROLES = {
    "data_engineer": ["data_engineer", "analytics_engineer"],
    "data_analyst": ["data_analyst"],
    "data_scientist": ["data_scientist"],
    "ai_ml_engineer": ["ml_engineer", "ai_engineer", "mlops_engineer", "ai_researcher"],
}


def target_role(role: str | None) -> str | None:
    """The target role an extracted role belongs to; None for every other job."""
    return next((target for target, roles in TARGET_ROLES.items() if role in roles), None)


def select_fields(names: list[str], custom: list[FieldSpec]) -> list[FieldSpec]:
    """The library fields named in the config, followed by the custom fields."""
    unknown = [n for n in names if n not in LIBRARY]
    if unknown:
        raise ValueError(f"unknown field(s) {unknown}; available: {sorted(LIBRARY)}")
    clash = [c.name for c in custom if c.name in names]
    if clash:
        raise ValueError(f"custom field(s) {clash} have the same name as a chosen library field")
    return [LIBRARY[n] for n in names] + list(custom)


def answer_model(fields: list[FieldSpec]) -> type[BaseModel]:
    """A Pydantic model of the expected answer; every key is required, extra keys are not."""
    definitions = {f.name: (f.python_type(), Field(..., description=f.description)) for f in fields}
    return create_model(  # type: ignore[call-overload]
        "JobFields", __config__=ConfigDict(extra="forbid"), **definitions
    )


def clean_answer(data: dict, fields: list[FieldSpec]) -> dict:
    """Keep exactly the configured fields, each cleaned to its type."""
    return {f.name: f.clean(data.get(f.name)) for f in fields}
