from datetime import date

import pytest

from jobmarket.text import dedupe_key, html_to_text, is_germany, matches_title, scrub_pii, to_date


def test_html_to_text_handles_escaped_html_and_lists():
    escaped = (
        "&lt;p&gt;Use &lt;b&gt;dbt&lt;/b&gt; &amp;amp; SQL.&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;A&lt;/li&gt;&lt;/ul&gt;"
    )
    assert html_to_text(escaped) == "Use dbt & SQL.\n- A"
    assert html_to_text(None) == ""


def test_scrub_pii_removes_contacts_but_keeps_numbers_that_matter():
    text = (
        "Mail jane.doe@example.com or call +49 30 1234567 / 030 123 456 78. "
        "Salary 54.000 - 75.000 EUR from 2026-10-01."
    )
    clean = scrub_pii(text)
    assert "example.com" not in clean
    assert "1234567" not in clean and "123 456 78" not in clean
    assert "54.000 - 75.000" in clean and "2026-10-01" in clean


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Data Engineer (m/w/d)", True),
        ("AI-Engineer (f/m/x)", True),
        ("Machine Learning Engineer", True),
        ("Maintenance Engineer", False),  # 'ai' inside a word must not match
        ("Data Consultant Trainee", False),
    ],
)
def test_matches_title(title, expected):
    assert matches_title(title, ["data engineer", "ai engineer", "machine learning"]) is expected


def test_is_germany():
    assert is_germany("Munich, Germany")
    assert is_germany("Remote", "Germany")
    assert is_germany("Köln")
    assert not is_germany("London")
    assert not is_germany(None)


def test_dedupe_key_ignores_gender_tags_legal_forms_and_case():
    a = dedupe_key("Data Engineer (m/w/d)", "Example GmbH", "Berlin, Germany")
    b = dedupe_key("data engineer", "Example", "Berlin")
    c = dedupe_key("Data Engineer - m/f/d", "EXAMPLE SE", "berlin")
    assert a == b == c == "data engineer|example|berlin"


def test_to_date():
    assert to_date("2026-07-23T12:00:12-04:00") == date(2026, 7, 23)
    assert to_date("2026-10-07T08:43:58.937Z") == date(2026, 10, 7)
    assert to_date(1791468286) == date(2026, 10, 8)
    assert to_date("not a date") is None
