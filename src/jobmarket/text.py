"""Small text helpers shared by all sources. Pure functions, no network."""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timezone

# --- HTML to plain text ---------------------------------------------------------------------

_BLOCK_END = re.compile(r"(?i)<br\s*/?>|</p>|</li>|</h[1-6]>|</div>|</tr>")
_LIST_ITEM = re.compile(r"(?i)<li[^>]*>")
_TAG = re.compile(r"<[^>]+>")


def html_to_text(value: str | None) -> str:
    """Turn HTML (also HTML that was escaped once more, as Greenhouse sends it) into text."""
    if not value:
        return ""
    text = html.unescape(value)  # "&lt;p&gt;" -> "<p>"
    text = _BLOCK_END.sub("\n", text)
    text = _LIST_ITEM.sub("- ", text)
    text = _TAG.sub("", text)
    text = html.unescape(text)  # entities inside the text, e.g. "&amp;"
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# --- Personal data ---------------------------------------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Phone numbers must start with +, 00 or 0 so that salaries ("54.000 - 75.000") and dates stay.
_PHONE = re.compile(
    r"(?<![\w.])(?:\+|00)\d{1,3}[\s()/-]*\d[\d\s()/-]{5,}\d"
    r"|(?<![\w.])0\d{2,5}[\s/-]+\d[\d\s/-]{3,}\d"
)


def scrub_pii(text: str) -> str:
    """Remove e-mail addresses and phone numbers (best effort) before text is stored."""
    text = _EMAIL.sub("[email removed]", text)
    return _PHONE.sub("[phone removed]", text)


# --- Matching --------------------------------------------------------------------------------


def normalise_words(value: str | None) -> str:
    """Lower-case, punctuation to spaces, single spaces, padded: ' senior data engineer '."""
    words = re.sub(r"[^\w]+", " ", (value or "").lower()).split()
    return f" {' '.join(words)} "


def matches_title(title: str | None, keywords: list[str]) -> bool:
    """True if any keyword appears in the title as whole words ('ai' does not match 'maintain')."""
    padded = normalise_words(title)
    return any(normalise_words(keyword) in padded for keyword in keywords)


GERMANY_HINTS = (
    "germany", "deutschland", "berlin", "munich", "münchen", "muenchen", "hamburg", "frankfurt",
    "cologne", "köln", "koeln", "düsseldorf", "duesseldorf", "stuttgart", "leipzig", "dresden",
    "hannover", "hanover", "nuremberg", "nürnberg", "nuernberg", "bremen", "essen", "dortmund",
    "karlsruhe", "heidelberg", "mannheim", "bonn", "potsdam", "aachen", "freiburg", "münster",
    "regensburg", "augsburg", "erlangen", "darmstadt", "wiesbaden", "mainz", "kiel", "jena",
)  # fmt: skip


def is_germany(*locations: str | None) -> bool:
    """True if any of the location strings looks German (a country name or a large city)."""
    text = normalise_words(" ".join(loc for loc in locations if loc))
    return any(normalise_words(hint) in text for hint in GERMANY_HINTS)


# --- Deduplication ---------------------------------------------------------------------------

# "(m/w/d)", "m/f/d", "(w/m/x)", "(all genders)", "(gn)": the German gender note on job titles.
_GENDER_TAG = re.compile(
    r"\(?\b[mwfdxh](?:\s*/\s*[mwfdxh]){1,3}\b\)?|\(all genders?\)|\(gn\)", re.I
)
_LEGAL_FORM = re.compile(r"\b(gmbh|ag|se|kg|co|mbh|ug|inc|ltd|llc|e\s?v)\b")


def company_key(company: str | None) -> str:
    """The company's name without its legal form: "Example GmbH" and "example" are one."""
    return " ".join(_LEGAL_FORM.sub(" ", normalise_words(company)).split())


def dedupe_key(title: str, company: str | None, location: str | None) -> str:
    """Same title + company + first city => same job, even when posted on several sources."""
    clean_title = normalise_words(_GENDER_TAG.sub(" ", title))
    city = (location or "").split(",")[0].lower()
    return "|".join((" ".join(clean_title.split()), company_key(company), " ".join(city.split())))


# --- Dates -----------------------------------------------------------------------------------


def to_date(value: str | int | float | None) -> date | None:
    """ISO strings ('2026-09-10', '2026-07-23T12:00:12-04:00') or Unix seconds -> date."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, tz=timezone.utc).date()
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None
