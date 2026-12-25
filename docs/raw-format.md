# Raw data format

Every `jobmarket collect` creates one folder. Its files are never changed afterwards, so
any later result can be rebuilt from them (`jobmarket load --rebuild`).

```text
data/raw/20261012T153000Z/        run id = start time in UTC
├── run.json                      what was run
├── arbeitsagentur.jsonl          one line per job, per source
├── arbeitnow.jsonl
├── greenhouse.jsonl
├── ashby.jsonl
├── lever.jsonl
└── personio.jsonl
```

## `run.json`

| Field | Meaning |
| --- | --- |
| `run_id` | Folder name; start time in UTC (`-2` is added if two runs start in the same second) |
| `started_at`, `finished_at` | ISO 8601 timestamps, UTC |
| `version` | `jobmarket` version that made the run |
| `config` | The complete settings used, as loaded from `config/config.yaml` |
| `sources` | Per source: `records` written, `error` (`null` if it worked) and `incomplete`: why the source was not read to the end, for example a limit or company boards that did not answer (`null` if it was). Runs before 2026-12-22 have no `incomplete` |

## `<source>.jsonl`

One JSON object per line, following [`schemas/raw-record.schema.json`](../schemas/raw-record.schema.json):

| Field | Meaning |
| --- | --- |
| `source` | Source name, e.g. `greenhouse` |
| `source_id` | The source's own id for the ad (unique within the source) |
| `fetched_at` | When it was fetched, UTC |
| `url` | Link to the ad |
| `payload` | What the source returned for this ad, unchanged, except as listed below |

Changes made to `payload` before saving:

- **Arbeitsagentur:** `{"search": <search result>, "detail": <job details or null>}`.
- **Greenhouse:** the `metadata` field is dropped: it holds internal data such as the
  recruiter's name and e-mail. A `company` field is added from `companies.yaml`.
- **Ashby, Lever:** a `company` field is added from `companies.yaml`.
- **Personio:** `{"xml": "<position>…</position>", "company": …}`. The feed is XML, so each
  position is kept as XML text: the English one, or the German one if the ad has no English
  text.

Only jobs whose title matches (`title_keywords`, or `title_topics` together with
`title_roles`) and, for feeds without a location filter, that look German are written. The filters are part of the saved `config`.

## From raw to the database

`jobmarket load` parses each line into a `Job` ([`schemas/job.schema.json`](../schemas/job.schema.json)),
removes e-mail addresses and phone numbers from the description, and upserts it into the
`jobs` table by `uid` (`<source>:<source_id>`), keeping `first_seen` and `last_seen`.
The `jobs_unique` view counts an ad once when it appears on several sources (same title,
company and city, ignoring gender notes like "(m/w/d)" and legal forms like "GmbH").
