# 0002 — Retire automated LinkedIn collection

- **Status:** accepted; the browser extension it mentions is dropped by decision 0005
- **Date:** 2026-10-12 (Phases 1–2)

## Context

Versions 1 and 2 collected LinkedIn job pages with a headless browser (Selenium, later
Playwright). The project's rules say every automated source must respect the site's
`robots.txt` and terms.

LinkedIn's `robots.txt` (checked 2026-10-12) ends with:

```text
User-agent: *
Disallow: /
```

so no automated client except the search engines it lists may fetch any page. The file
also disallows `/jobs-guest/` explicitly, and its header says automated access without
permission is prohibited. The User Agreement bans scraping too. In Phase 0, job pages
fetched without cookies were already blocked (HTTP 999).

## Decision

- The automated LinkedIn extractor is removed from the codebase. It stays available in
  the git history (tag `v2.1.0`).
- Playwright and Selenium are no longer dependencies, which also removes the large
  browser downloads from the setup.
- LinkedIn data is used only in ways a person drives: capturing an ad while browsing
  (browser extension, Phase 4) and the user's own data export.

## Consequences

- Phases 1–2 run on sources that allow automated access: the Bundesagentur für Arbeit
  API, Arbeitnow, and company boards on Greenhouse, Ashby and Personio.
- LinkedIn coverage comes back in Phase 4, at human pace, through the shared JobPosting
  parser (`jobmarket.jsonld`).
