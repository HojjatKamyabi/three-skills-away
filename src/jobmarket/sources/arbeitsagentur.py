"""Bundesagentur für Arbeit (Federal Employment Agency) job search API.

Search: ``GET {BASE}/pc/v6/jobs`` (paged). Full ad: ``GET {BASE}/pc/v4/jobdetails/{base64(refnr)}``.
The API key below is the public client id the agency's own website uses.
Docs (community): https://github.com/bundesAPI/jobsuche-api
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Iterator

import requests

from jobmarket.models import Job, RawRecord
from jobmarket.sources.base import Source
from jobmarket.text import matches_title, to_date

log = logging.getLogger(__name__)

BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
PAGE_SIZE = 50
SALARY_PERIOD = {"JAHRESGEHALT": "year", "MONATSGEHALT": "month", "STUNDENLOHN": "hour"}


class Arbeitsagentur(Source):
    name = "arbeitsagentur"

    def search_pages(self, query: str) -> Iterator[dict]:
        """Yield search results for one query, page by page."""
        params = {
            "was": query,
            "angebotsart": 1,  # 1 = paid employment (no training courses or self-employment)
            "veroeffentlichtseit": self.search.max_age_days,
            "size": PAGE_SIZE,
        }
        if self.search.location:
            params |= {"wo": self.search.location, "umkreis": self.search.radius_km}
        page = 1
        while True:
            data = self.http.get_json(f"{BASE}/pc/v6/jobs", {**params, "page": page}, HEADERS)
            results = data.get("ergebnisliste") or []
            yield from results
            if not results or page * PAGE_SIZE >= data.get("maxErgebnisse", 0):
                return
            page += 1

    def collect(self) -> Iterator[RawRecord]:
        seen: set[str] = set()
        for query in self.search.queries:
            for item in self.search_pages(query):
                ref = item.get("referenznummer")
                title = item.get("stellenangebotsTitel", "")
                # The keyword search is broad, so keep only titles that really match.
                if not ref or ref in seen or not matches_title(title, self.search.title_keywords):
                    continue
                seen.add(ref)
                yield self.record(ref, job_url(item), {"search": item, "detail": self.detail(ref)})

    def detail(self, ref: str) -> dict | None:
        ref_b64 = base64.b64encode(ref.encode()).decode()
        try:
            return self.http.get_json(f"{BASE}/pc/v4/jobdetails/{ref_b64}", headers=HEADERS)
        except requests.RequestException as err:  # ads expire fast; keep the search result
            log.warning("arbeitsagentur: no details for %s (%s)", ref, err)
            return None

    @staticmethod
    def parse(record: RawRecord) -> Job:
        search = record.payload["search"]
        detail = record.payload.get("detail") or {}
        place = ((search.get("stellenlokationen") or [{}])[0]).get("adresse", {})
        salary_min = detail.get("gehaltsspanneVon")
        return Job(
            source=record.source,
            source_id=record.source_id,
            url=record.url,
            title=search["stellenangebotsTitel"],
            company=search.get("firma"),
            location=", ".join(p for p in (place.get("ort"), place.get("region")) if p) or None,
            country="DE",
            remote=search.get("homeofficemoeglich"),
            posted_at=to_date(
                search.get("datumErsteVeroeffentlichung")
                or search.get("veroeffentlichungszeitraum", {}).get("von")
            ),
            employment_type="full_time" if search.get("arbeitszeitVollzeit") else None,
            salary_min=salary_min,
            salary_max=detail.get("gehaltsspanneBis"),
            salary_currency="EUR" if salary_min else None,
            salary_period=SALARY_PERIOD.get(detail.get("verguetungsangabe", "")),
            description=detail.get("stellenangebotsBeschreibung") or "",
        )


def job_url(item: dict) -> str:
    """The partner board's link if the ad came from one, else the agency's own page."""
    return item.get("externeURL") or (
        f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{item['referenznummer']}"
    )
