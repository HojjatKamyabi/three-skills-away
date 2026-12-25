# Contributing

Thanks for helping. This page is the whole workflow; it is short on purpose.

## Set up

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. In the repository folder:

   ```bash
   uv sync --all-extras          # creates .venv with everything, from uv.lock
   uv run pre-commit install     # checks run before each commit
   uv run pytest                 # all tests should pass
   ```

## Make a change

1. Open or pick an issue, then create a branch: `git switch -c feat/short-name`.
2. Make one change. Add or update a test for it.
3. Run `uv run pytest` and `uv run pre-commit run --all-files`.
4. Commit with a [Conventional Commits](https://www.conventionalcommits.org/) message:
   `feat: add Lever source`, `fix: parse Ashby salaries without a currency`,
   `docs: …`, `test: …`, `chore: …`.
5. Open a pull request. CI must be green before merging (squash merge).

## Add a source

1. Write `src/jobmarket/sources/<name>.py` with a class that has `collect()` (network) and
   `parse()` (no network). `arbeitnow.py` is the simplest example; for one board per
   company, copy `greenhouse.py`.
2. Register it in `src/jobmarket/sources/__init__.py` and add a switch in `config.py` and
   `config/config.yaml`.
3. Save a small, trimmed sample response in `tests/fixtures/` (replace ad texts with short
   invented text) and add tests to `tests/test_sources.py`.
4. Check the site's `robots.txt` and terms, and record the source in
   `docs/decisions/0001-job-sources.md`.

## Add an extraction field

Most new fields need no code: add them under `llm.custom_fields` in `config/config.yaml`
(see [docs/extraction.md](docs/extraction.md)). To add a field to the built-in library for
everyone, add a `FieldSpec` to `LIBRARY` in `src/jobmarket/fields.py` and a row to the
field table in `docs/extraction.md`.

## Tests

- `uv run pytest` runs the offline tests (no network, a few seconds).
- `uv run pytest -m live` runs a few real requests per source. CI runs these weekly.

## Releases

Version numbers follow Semantic Versioning. To release: update `version` in
`pyproject.toml` and `CITATION.cff`, move the changes in `CHANGELOG.md` under the new
version, commit, then tag `vX.Y.Z` and push the tag.
