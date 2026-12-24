# 0004 — Pause the Arbeitsagentur until it gives permission

- **Status:** accepted
- **Date:** 2026-12-22

## Context

Decision 0001 made the job search of the Bundesagentur für Arbeit (BA) a primary source. Only
its `robots.txt` had been checked, and that allows everything. Its
[terms of use](https://www.arbeitsagentur.de/nutzungsbedingungen) do not: section 2a (3), last
changed on 2026-11-10, forbids robots, and forbids using its interfaces without authorisation
to collect and evaluate data. The BA offers no official API for its job search; the one this
project used is documented by volunteers.

Decision 0002 says that every automated source must respect both the site's `robots.txt` and its
terms.

## Decision

- The BA is a paused source: off in `config/config.yaml` until the BA gives permission. The
  code and its offline tests stay, so it can be switched on again.
- The BA is asked for permission or for one of its cooperation models for job boards.
- The other sources carry the project: Arbeitnow and the company job boards.

## The other sources, checked on 2026-12-22

| Source | What it says |
| --- | --- |
| Arbeitnow | The API is free for non-commercial use and asks for a link back. The website's own materials may not be displayed publicly. |
| Greenhouse, Lever, Ashby, Personio | Each documents its job feed as public, without a key. Their terms were read as well: see below. |
| Adzuna | Not used: publishing figures based on its ads needs a commercial licence. |

### The company board providers' terms

Read on 2026-12-22. None of them forbids reading the public job feeds, so all four are used. Their
terms are contracts with the companies that pay for the software or build on it; none has a rule
for other readers of the feeds. This is a careful reading, not legal advice.

| Provider | Terms read | `robots.txt` of the feed |
| --- | --- | --- |
| Greenhouse | [Legal pages](https://www.greenhouse.com/legal) and Master Subscription Agreement: nothing about automated reading. Its documentation asks for a key only to send applications. | Allows all but `/embed/` |
| Lever | [Terms of Service](https://www.lever.co/legal/terms-of-service) of 2023-08-25 and [those of its owner Employ](https://www.employinc.com/terms-of-service) of 2025-02-19: nothing about automated reading, but the service may not be used for benchmarking or to compete with it. Its [documentation](https://github.com/lever/postings-api) says that published jobs are public and may be scraped by third parties. | Allows all, one request a second |
| Ashby | [Customer Terms](https://www.ashbyhq.com/resources/terms) of 2025-09-29: nothing about automated reading, but the service may not be used to build a competing product. | None served (error 401) |
| Personio | [API terms](https://developer.personio.de/v1.0/docs/tos-api-security-1) for partners: reasonable request volume, and no public directories made from API data without consent. The job feed itself needs no account. The terms on personio.com could not be read, because the site blocks automated readers. | Allows all |

What follows for this project:

- Only the feeds are read, at most one request a second per provider. Lever's career pages
  (`jobs.lever.co`) are not read: they reserve their texts against AI training. No model is
  trained on any ad.
- Only figures are published, never a list of jobs or companies made from these feeds. A public
  job list would need Personio's consent first.

## Consequences

- Far fewer ads. A count on 2026-12-22 found 63 unique jobs on 74 company boards and in one week
  of Arbeitnow. In Phase 0 the BA listed 888 jobs for "Data Engineer" alone.
- The company list matters even more, and the title keywords need to cover more AI and data
  roles.
- Runs collected before this decision may contain BA jobs. They are not used for published
  figures.
