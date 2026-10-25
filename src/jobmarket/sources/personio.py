"""Personio public XML job feeds: one feed per company, no key.

Endpoint: https://{slug}.jobs.personio.de/xml?language=en
Each <position> is stored as XML text in the raw record, so it can be parsed again later.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator

from jobmarket.config import Company
from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import CompanyBoardSource
from jobmarket.text import html_to_text, is_germany, matches_title, to_date

URL = "https://{slug}.jobs.personio.de/xml"


def offices(position: ET.Element) -> list[str]:
    main = position.findtext("office")
    extra = [o.text for o in position.findall("additionalOffices/office") if o.text]
    return [o for o in (main, *extra) if o]


class Personio(CompanyBoardSource):
    name = "personio"

    def collect_company(self, company: Company) -> Iterator[RawRecord]:
        xml = self.http.get_text(URL.format(slug=company.slug), params={"language": "en"})
        for position in ET.fromstring(xml).findall("position"):
            if not matches_title(position.findtext("name", ""), self.search.title_keywords):
                continue
            if not is_germany(*offices(position)):
                continue
            job_id = position.findtext("id")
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
