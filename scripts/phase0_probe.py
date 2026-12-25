"""Phase 0 probe: check that each API job source answers and returns full ad text.

Run from the repo root:

    python scripts/phase0_probe.py

Raw responses are saved unchanged to data/phase0/<UTC timestamp>/ together with a
manifest (URL, HTTP status, SHA-256 of each file) and a summary.json. That folder is
not committed: BA job details can contain contact names, so fixtures for the test
suite are trimmed and anonymised later (Phase 2).

Only the Python standard library is used, so nothing needs to be installed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DELAY_S = 1.0  # pause after every request, to stay polite
USER_AGENT = "jobmarket-phase0-probe/0.1 (research project)"

BA_BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
BA_KEY = "jobboerse-jobsuche"  # public client id used by the BA's own web app
BA_QUERIES = ["Data Engineer", "Machine Learning Engineer", "AI Engineer"]
BA_DETAILS_PER_QUERY = 3

# Company boards confirmed to exist on 2026-10-08 (slug = company id on the ATS).
GREENHOUSE = ["celonis", "helsing", "getyourguide", "n26"]
ASHBY = ["langdock", "n8n", "deepl"]
PERSONIO = ["personio"]

AI_DATA_TITLE = (
    "data engineer",
    "machine learning",
    " ml ",
    " ai ",
    "mlops",
    "llm",
    "data scien",
    "analytics engineer",
    "data platform",
)


def fetch(url: str, headers: dict | None = None) -> tuple[int, bytes]:
    """GET a URL; return (status, body). Status 0 means no connection."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()
    except urllib.error.URLError as err:
        return 0, str(err.reason).encode()
    finally:
        time.sleep(DELAY_S)


class Recorder:
    """Saves raw responses and keeps a manifest of what was fetched."""

    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.manifest: list[dict] = []
        self.summary: list[dict] = []

    def save(self, name: str, url: str, status: int, body: bytes) -> None:
        path = self.out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        self.manifest.append(
            {
                "file": name,
                "url": url,
                "status": status,
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
        )

    def row(
        self,
        source: str,
        target: str,
        status: int,
        items: int | str,
        full_text: int | str,
        note: str = "",
    ) -> None:
        self.summary.append(
            {
                "source": source,
                "target": target,
                "status": status,
                "items": items,
                "with_full_text": full_text,
                "note": note,
            }
        )

    def write(self) -> None:
        (self.out_dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2))
        (self.out_dir / "summary.json").write_text(json.dumps(self.summary, indent=2))


def is_ai_data(title: str) -> bool:
    padded = f" {title.lower()} "
    return any(word in padded for word in AI_DATA_TITLE)


def probe_ba(rec: Recorder) -> None:
    headers = {"X-API-Key": BA_KEY}
    for query in BA_QUERIES:
        params = urllib.parse.urlencode({"was": query, "angebotsart": 1, "size": 25, "page": 1})
        url = f"{BA_BASE}/pc/v6/jobs?{params}"
        status, body = fetch(url, headers)
        slug = query.lower().replace(" ", "-")
        rec.save(f"ba/search_{slug}.json", url, status, body)
        if status != 200:
            rec.row("ba", query, status, 0, 0, "search failed")
            continue
        data = json.loads(body)
        jobs = data.get("ergebnisliste", [])
        with_text = 0
        for job in jobs[:BA_DETAILS_PER_QUERY]:
            ref = job["referenznummer"]
            ref_b64 = base64.b64encode(ref.encode()).decode()
            detail_url = f"{BA_BASE}/pc/v4/jobdetails/{ref_b64}"
            d_status, d_body = fetch(detail_url, headers)
            rec.save(f"ba/detail_{ref}.json", detail_url, d_status, d_body)
            if d_status == 200 and json.loads(d_body).get("stellenangebotsBeschreibung"):
                with_text += 1
        rec.row(
            "ba",
            query,
            status,
            data.get("maxErgebnisse", len(jobs)),
            f"{with_text}/{min(len(jobs), BA_DETAILS_PER_QUERY)}",
            "items = total matches in Germany",
        )


def probe_arbeitnow(rec: Recorder) -> None:
    url = "https://www.arbeitnow.com/api/job-board-api?page=1"
    status, body = fetch(url)
    rec.save("arbeitnow/page_1.json", url, status, body)
    if status != 200:
        rec.row("arbeitnow", "page 1", status, 0, 0, "failed")
        return
    jobs = json.loads(body).get("data", [])
    ai_data = sum(is_ai_data(j.get("title", "")) for j in jobs)
    with_text = sum(bool(j.get("description")) for j in jobs)
    rec.row("arbeitnow", "page 1", status, len(jobs), with_text, f"{ai_data} AI/data titles")


def probe_greenhouse(rec: Recorder) -> None:
    for slug in GREENHOUSE:
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        status, body = fetch(url)
        rec.save(f"greenhouse/{slug}.json", url, status, body)
        if status != 200:
            rec.row(
                "greenhouse", slug, status, 0, 0, "board not found" if status == 404 else "failed"
            )
            continue
        jobs = json.loads(body).get("jobs", [])
        ai_data = sum(is_ai_data(j.get("title", "")) for j in jobs)
        rec.row(
            "greenhouse",
            slug,
            status,
            len(jobs),
            sum(bool(j.get("content")) for j in jobs),
            f"{ai_data} AI/data titles",
        )


def probe_ashby(rec: Recorder) -> None:
    for slug in ASHBY:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
        status, body = fetch(url)
        rec.save(f"ashby/{slug}.json", url, status, body)
        if status != 200:
            rec.row("ashby", slug, status, 0, 0, "board not found" if status == 404 else "failed")
            continue
        jobs = json.loads(body).get("jobs", [])
        with_salary = sum(bool(j.get("compensation", {}).get("compensationTiers")) for j in jobs)
        rec.row(
            "ashby",
            slug,
            status,
            len(jobs),
            sum(bool(j.get("descriptionPlain")) for j in jobs),
            f"{with_salary} with salary data",
        )


def probe_personio(rec: Recorder) -> None:
    for slug in PERSONIO:
        url = f"https://{slug}.jobs.personio.de/xml?language=en"
        status, body = fetch(url)
        rec.save(f"personio/{slug}.xml", url, status, body)
        if status != 200:
            rec.row("personio", slug, status, 0, 0, "failed")
            continue
        positions = ET.fromstring(body).findall("position")
        with_text = sum(p.find("jobDescriptions/jobDescription") is not None for p in positions)
        rec.row("personio", slug, status, len(positions), with_text)


def main() -> int:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rec = Recorder(ROOT / "data" / "phase0" / stamp)
    for probe in (probe_ba, probe_arbeitnow, probe_greenhouse, probe_ashby, probe_personio):
        try:
            probe(rec)
        except Exception as err:  # keep going: one broken source must not hide the others
            rec.row(probe.__name__.removeprefix("probe_"), "-", -1, 0, 0, f"error: {err!r}")
    rec.write()

    print(f"{'source':<11} {'target':<26} {'http':>4} {'items':>6} {'full text':>9}  note")
    for r in rec.summary:
        print(
            f"{r['source']:<11} {r['target']:<26} {r['status']:>4} {str(r['items']):>6} "
            f"{str(r['with_full_text']):>9}  {r['note']}"
        )
    print(f"\nRaw responses and manifest: {rec.out_dir.relative_to(ROOT)}")
    failed_sources = {r["source"] for r in rec.summary if r["status"] != 200}
    working_sources = {r["source"] for r in rec.summary if r["status"] == 200}
    return 1 if failed_sources - working_sources else 0


if __name__ == "__main__":
    sys.exit(main())
