"""Personio public XML job feeds: one feed per company, no key.

Endpoint: https://{slug}.jobs.personio.de/xml?language=en
Every language lists the same ads, but an ad that was only written in German has no text in the
English feed. The German feed is then read as well.
Each <position> is stored as XML text in the raw record, so it can be parsed again later.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator

from jobmarket.config import Company
from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import CompanyBoardSource
from jobmarket.text import html_to_text, is_germany, to_date

URL = "https://{slug}.jobs.personio.de/xml"


def offices(position: ET.Element) -> list[str]:
    main = position.findtext("office")
    extra = [o.text for o in position.findall("additionalOffices/office") if o.text]
    return [o for o in (main, *extra) if o]


def has_text(position: ET.Element) -> bool:
    return any((v.text or "").strip() for v in position.iter("value"))


class Personio(CompanyBoardSource):
    name = "personio"

    def positions(self, slug: str, language: str) -> list[ET.Element]:
        xml = self.http.get_text(URL.format(slug=slug), params={"language": language})
        return ET.fromstring(xml).findall("position")

    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        german: dict[str | None, ET.Element] | None = None  # read once, and only if needed
        for position in self.positions(company.slug, "en"):
            if not self.title_matches(position.findtext("name")):
                continue
            if not is_germany(*offices(position)):
                continue
            job_id = position.findtext("id")
            if not has_text(position):
                if german is None:
                    german = {p.findtext("id"): p for p in self.positions(company.slug, "de")}
                position = german.get(job_id, position)
            yield self.record(
                job_id,
                f"https://{company.slug}.jobs.personio.de/job/{job_id}",
                {"xml": ET.tostring(position, encoding="unicode"), "company": company.name},
            )

    @staticmethod
    def parse(record: RawRecord) -> Job:
        position = ET.fromstring(record.payload["xml"])
        sections = [
            f"{d.findtext('name', '')}\n{html_to_text(d.findtext('value', ''))}".strip()
            for d in position.findall("jobDescriptions/jobDescription")
        ]
        kinds = [position.findtext("employmentType"), position.findtext("schedule")]
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=position.findtext("name", ""),
            company=record.payload.get("company") or position.findtext("subcompany"),
            location=", ".join(offices(position)) or None,
            country="DE",
            posted_at=to_date(position.findtext("createdAt")),
            employment_type=", ".join(k for k in kinds if k) or None,
            description="\n\n".join(sections),
        )
