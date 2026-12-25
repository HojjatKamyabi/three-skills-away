# 0001 — Job sources for AI and data-engineering jobs in Germany

- **Status:** accepted; the Bundesagentur für Arbeit is paused by decision 0004, and the browser
  extension is dropped by decision 0005
- **Date:** 2026-10-08 (Phase 0)

## Context

The project focuses on AI, machine-learning and data-engineering jobs in Germany.
In Phase 0 each candidate source was tested with a small number of requests:
the APIs from a browser, and LinkedIn, StepStone and Indeed through a real
browser session. `scripts/phase0_probe.py` repeats the API checks from plain
Python and saves the raw responses to `data/phase0/` (not committed).

## Findings

| Source | Access | Full ad text | What we saw |
| --- | --- | --- | --- |
| Bundesagentur für Arbeit (BA) | Search `pc/v6/jobs`, details `pc/v4/jobdetails/{base64(refnr)}`, header `X-API-Key: jobboerse-jobsuche` | Yes: 12 of 12 detail calls returned `stellenangebotsBeschreibung`; salary range fields when given | Paid jobs in Germany: Data Engineer 888, AI Engineer 477, Data Scientist 294, Analytics Engineer 221, ML Engineer 120, MLOps 92. About 20% of Data Engineer ads are from temp agencies (Akkodis alone: 85). Many ads are cross-posted from partner boards (`externeURL`). Matching is loose: only 27 of the first 100 "Machine Learning Engineer" results have that in the title. Search `pc/v4` and details `v5`/`v6` did not answer. |
| Arbeitnow | Free JSON feed, no key | Yes (median about 5,700 characters) | No search parameters: 1,650 jobs in 6 days, about 8% with AI/data titles; includes UK and other countries; about half are in German. Filter locally. |
| Greenhouse boards | `boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true`, no key | Yes | 9 of 10 guessed German tech boards exist (Celonis, Helsing, GetYourGuide, N26, Flix, HelloFresh, SumUp, …), with 3 to 12 AI/data roles in Germany each. |
| Ashby boards | `api.ashbyhq.com/posting-api/job-board/{slug}`, no key | Yes | 5 of 8 guessed boards exist (DeepL, n8n, Langdock, Tacto, Enpal). Salary data where the company publishes it. |
| Personio XML | `{slug}.jobs.personio.de/xml`, no key | Yes, split into sections | Structured seniority, years of experience and occupation fields. |
| LinkedIn | Guest search API: 10 cards per request, no description | No, not automatically | 3 attempts to fetch job pages without cookies got HTTP 999 or an empty page. Automated detail fetching is unreliable as well as against the terms. |
| StepStone | Job pages, in a browser | Yes: JobPosting JSON-LD with description, date and employment type | 1,063 "Data Engineer" hits. |
| Indeed | Job pages, in a browser | Yes: JobPosting JSON-LD (4,214 characters in the test) | "2,000+" Data Engineer jobs. |

## Decision

1. **Primary sources, collected by Python on a schedule:** company job boards
   (Greenhouse, Ashby, Lever, Personio) from a curated list of German AI/data
   employers in `companies.yaml`, plus the BA API and Arbeitnow.
2. **Secondary sources, collected by the browser extension at user pace:**
   StepStone, Indeed and LinkedIn, all read with one shared JobPosting JSON-LD
   parser.
3. **Dropped:** automated LinkedIn detail fetching.
4. **Later or optional:** Adzuna, Remotive (remote-only; terms allow at most a
   few requests a day), Hacker News "Who is hiring" (historical comparison).

## Consequences

- The company list becomes the core asset. It grows whenever a captured job
  links to a Greenhouse, Ashby, Lever or Personio page.
- Every source writes the same raw format. StepStone, Indeed and LinkedIn
  share the JSON-LD parser.
- Title matching is needed on top of BA search results, because its keyword
  search is broad.
- Still open: confirm that the BA API also answers plain Python requests
  (run `python scripts/phase0_probe.py`).
