---
name: Broken source
about: A job source returns errors, no jobs, or fields that no longer parse
labels: broken-source
---

**Source** (arbeitnow, greenhouse, ashby, lever, personio, …):

**What changed** (error message, empty result, missing field):

**When it started** (date of the last run that worked, if known):

**Run folder** (`data/raw/<run_id>`) and the `sources` part of its `run.json`
(remove any ad text first, this page is public):

Next steps for the fix: capture a new trimmed sample in `tests/fixtures/`, update the parser,
and make the test pass.
