"""The keyword baseline: read an ad by plain word matching, without any AI.

It is the bar the AI has to clear, so it is meant to be simple and fair, not clever: every skill
the ad names counts as a must-have, because word matching cannot tell what is required.
"""

from __future__ import annotations

import re

from jobmarket.facts import AdFacts
from jobmarket.skills import LONGEST_SKILL, WORD, SkillMap

# Spellings that are also everyday words count only as written here: "go", "the rest" and
# "you excel at" are not skills. In job ads, "CV" is the document and never computer vision.
EVERYDAY_WORDS = {
    "go": "Go",
    "rest": "REST",
    "r": "R",
    "excel": "Excel",
    "spark": "Spark",
    "cv": "",
}
NOT_THE_LANGUAGE = re.compile(r"\bgo[- ](?:live|to[- ]market)\b", re.I)

# The first rule that fits the title decides.
TITLE_ROLES = [
    ("data_engineer", re.compile(r"analytics engineer", re.I)),
    ("data_analyst", re.compile(r"analy[st]|\bbi\b|business intelligence", re.I)),
    ("data_scientist", re.compile(r"data scien|datenwissen|applied scien|statisti", re.I)),
    (
        "data_engineer",
        re.compile(
            r"data(?:\W+\w+)? engineer|data (?:platform|warehouse|architect)|dateningen|"
            r"\betl\b|\bdwh\b|big data",
            re.I,
        ),
    ),
    (
        "ai_ml_engineer",
        re.compile(
            r"machine learning|deep learning|computer vision|\b(?:ai|ki|ml|nlp)\b|llm|mlops|genai|"
            r"agentic",
            re.I,
        ),
    ),
]

# "German is a plus" welcomes German but does not ask for it.
GERMAN_WELCOME = re.compile(
    r"\bgerman\b[^.;\n]{0,20}\b(?:plus|advantage|bonus|nice to have)\b"
    r"|\bdeutsch\w*[^.;\n]{0,40}\b(?:von vorteil|wünschenswert|kein muss)\b",
    re.I,
)
GERMAN = re.compile(
    r"deutschkenntnis|deutsch-? (?:und|&) englisch|englisch-? (?:und|&) deutsch"
    r"|(?:flie(?:ß|ss)end|verhandlungssicher|sehr gut|gut)\w*[^.\n]{0,25}\bdeutsch"
    r"|\bdeutsch\w*[^.\n]{0,25}(?:flie(?:ß|ss)end|verhandlungssicher|wort und|\b[abc][12]\b)"
    r"|\bdeutsche (?:und englische )?sprache"
    r"|(?:fluen\w+|proficien\w+|speak|native|business|good|excellent|strong)[^.\n]{0,25}\bgerman\b"
    r"|\bgerman\b[^.\n]{0,25}(?:fluen|proficien|language|skills|speak|required|\b[abc][12]\b)",
    re.I,
)
JUNIOR_TITLE = re.compile(
    r"junior|graduate|\bintern(?:ship)?\b|praktik|werkstud|working student|trainee|absolvent", re.I
)
ONE_YEAR = re.compile(
    r"(?<![\d.,–-])\b(?:0|1|one|ein(?:em)?)\b\+?(?:\s*(?:-|–|to|bis)\s*\d+)?\+?\s*(?:years?|jahr\w*)"
    r"[^.\n]{0,40}(?:experience|erfahrung)",
    re.I,
)


def keyword_facts(title: str, description: str, skills: SkillMap) -> AdFacts:
    text = f"{title}\n{description}"
    return AdFacts(
        must_have=[[name] for name in keyword_skills(text, skills)],
        nice_to_have=[],
        role=title_role(title),
        asks_german=GERMAN.search(GERMAN_WELCOME.sub(" ", text)) is not None,
        open_to_juniors=bool(JUNIOR_TITLE.search(title) or ONE_YEAR.search(text)),
    )


def keyword_skills(text: str, skills: SkillMap) -> list[str]:
    """Every skill of skills.yaml that the text names, in any known spelling."""
    words = WORD.findall(NOT_THE_LANGUAGE.sub(" ", text))
    found: dict[str, None] = {}  # a dict keeps the order and drops repetitions
    for start in range(len(words)):
        for end in range(start + 1, min(start + LONGEST_SKILL, len(words)) + 1):
            written = "".join(words[start:end])
            key = written.lower()
            if key in skills.lookup and EVERYDAY_WORDS.get(key, written) == written:
                found[skills.lookup[key].name] = None
    return list(found)


def title_role(title: str) -> str | None:
    """The target role a job title points to."""
    return next((role for role, pattern in TITLE_ROLES if pattern.search(title)), None)
