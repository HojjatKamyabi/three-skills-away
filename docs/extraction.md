# LLM extraction

`jobmarket extract` reads every unique job and asks a language model for the fields listed
in `config/config.yaml` (required and welcome skills, role, seniority, German level, …). Answers
are cached, so running it again costs nothing and gives exactly the same result.

## Quick start

1. Get an API key, e.g. at [openrouter.ai/keys](https://openrouter.ai/keys) (free models
   exist; use a separate key with a low credit limit).
2. Copy `.env.example` to `.env` and put the key after `LLM_API_KEY=`.
3. Try it on a few jobs first, then run all:

   ```bash
   uv run jobmarket extract --dry-run     # how many LLM calls are needed? (free)
   uv run jobmarket extract --limit 5     # extract 5 jobs, check the result
   uv run jobmarket extract               # the rest
   uv run jobmarket skills                # most frequent skills
   uv run jobmarket app                   # charts for skills, roles and seniority
   ```

If a run stops (rate limit, no credit), just run it again later: finished jobs are cached and
are not sent again.

## Choosing a provider

Switching provider means changing `provider` and `model` in `config/config.yaml`:

| provider | model example | key | notes |
| --- | --- | --- | --- |
| `openrouter` | `openai/gpt-oss-20b:free` | `LLM_API_KEY` | Many models behind one key. Free models (`:free`) have low daily limits; keep `delay_s: 3`. |
| `openai` | a model from OpenAI's model list | `LLM_API_KEY` | Paid. |
| `ollama` | `qwen2.5:7b` | none | Runs on your own computer: install [Ollama](https://ollama.com), run `ollama pull qwen2.5:7b`. Free and private, but slower. Set `delay_s: 0`. |
| `custom` | your model name | `LLM_API_KEY` | Any other OpenAI-compatible server; also set `base_url`. |

For reproducible research, prefer a fixed model version (not a model "router") and keep the
`data/llm_cache` folder together with `data/raw`.

## Fields

Pick fields from this list under `llm.fields`:

| field | type | meaning |
| --- | --- | --- |
| `must_have_skills` | groups | Technical skills the ad requires, see [below](#must-have-nice-to-have-and-alternative-skills) |
| `nice_to_have_skills` | list | Technical skills the ad welcomes but does not require |
| `technical_skills` | list | All technical skills in one flat list, for studies that do not need the difference (off by default) |
| `soft_skills` | list | Non-technical skills |
| `role` | choice | data_engineer, analytics_engineer, ml_engineer, ai_engineer, mlops_engineer, data_scientist, ai_researcher, data_analyst, software_engineer, other |
| `seniority` | choice | intern, working_student, junior, mid, senior, lead, principal, manager, unknown |
| `years_experience_min` | integer | Minimum years of experience, if stated |
| `education_level` | choice | none, vocational, bachelor, master, phd, unknown |
| `ad_language` | choice | german, english, other: the language the ad is written in |
| `german_level` | choice | none, basic, good, fluent, native, unknown |
| `english_level` | choice | none, basic, good, fluent, native, unknown |
| `remote_policy` | choice | onsite, hybrid, remote, unknown |
| `contract_type` | choice | permanent, fixed_term, freelance, internship, working_student, unknown |
| `salary_min_eur_year` | number | Lowest yearly salary in EUR, only if the ad states one |
| `salary_max_eur_year` | number | Highest yearly salary in EUR, only if the ad states one |
| `visa_sponsorship` | boolean | true / false if the ad says so, null if not mentioned |

### Must-have, nice-to-have and alternative skills

An ad that asks for "Python and AWS, Azure or GCP, ideally dbt" becomes:

```json
{"must_have_skills": [["Python"], ["AWS", "Azure", "GCP"]], "nice_to_have_skills": ["dbt"]}
```

Each inner list is one requirement, and knowing one skill of it is enough. A tool that only
appears in the tasks or in the company's tech stack is in neither list, because the ad does not
ask for it.

### Target roles

The extracted `role` is mapped to the four roles a job seeker can choose (`target_role` in the
database):

| target_role | role |
| --- | --- |
| `data_engineer` | data_engineer, analytics_engineer |
| `data_analyst` | data_analyst (includes BI) |
| `data_scientist` | data_scientist |
| `ai_ml_engineer` | ml_engineer, ai_engineer, mlops_engineer, ai_researcher |
| none (`NULL`) | software_engineer, other |

### Adding your own field

Add it under `llm.custom_fields`. No code changes are needed:

```yaml
custom_fields:
  - name: on_call_duty            # lower case, letters, digits and _
    type: boolean                 # text | number | integer | boolean | list | groups | choice
    description: true if the job includes on-call or weekend duty.
  - name: team_language
    type: choice
    choices: [english, german, mixed, unknown]
    description: The main working language of the team.
```

Write the description as an instruction for the model: it is shown to it word for word.
Adding or changing a field changes the request, so the next `extract` asks the model again
for every job. Use `--dry-run` first to see how many calls that means.

## Skill names

Models write the same skill in different ways ("PySpark", "Apache Spark", "spark"). The file
`config/skills.yaml` maps such spellings to one name. `jobmarket skills` lists the most
frequent skills and marks the ones that are not in the file yet; add them there, then run
`jobmarket extract` again (no LLM calls: only the mapping is redone).

After the mapping, the answer is tidied:

- Two spellings of one skill in a group become one, and a repeated requirement counts once.
- A skill that is both must-have and nice-to-have counts as must-have.
- A skill that the ad does not contain, in any known spelling, is dropped. `extract` prints how
  many were dropped and which. If a dropped skill was in the ad after all, its spelling is missing
  in `skills.yaml`: add it there, also in German. This check ignores capitals, so it cannot tell
  the language Go from the word "go".
- **Broad skills** (machine learning, deep learning, LLMs, NLP, computer vision) are marked
  `broad: true` in the file. They are stored like the others; `jobmarket skills` shows the mark.

## How good is it?

`jobmarket gold` measures the answers against ads labelled by hand, next to plain word matching. See
[gold-set.md](gold-set.md).

## How it stays reproducible

- **Temperature 0** and a **JSON Schema** for the answer, so the model answers in a fixed format.
- **Cache:** each answer is stored in `data/llm_cache/<model>.jsonl` under a key made from the
  model, the full prompt (including the field descriptions), the answer format, the ad text and
  the temperature. If any of these changes, the model is asked again; otherwise never.
- **Traceability:** every row in the `extractions` table records the provider, the requested
  model, the model that actually answered (`model_served`) and a hash of the prompt.
- **The prompt** is a plain text file, `prompts/extract.md`, tracked in Git.
- **Long ads** are sent in full by default. If your model has a small context window, set
  `max_input_chars`; the ad is then shortened to its beginning plus the requirements section
  ("Ihr Profil", "Requirements", …).

## Using the results in Python or R

The `job_fields` view has one row per unique job with `role`, `target_role`, `seniority`,
`remote_policy`, `german_level`, `ad_language`, `must_have_skills` (JSON list of groups),
`nice_to_have_skills` and `skills` (JSON lists; `skills` holds all of them) and all fields as the
model gave them in `extracted` (JSON):

```sql
SELECT role, count(*) AS jobs FROM job_fields WHERE role IS NOT NULL GROUP BY role;
SELECT json_extract_string(extracted, '$.contract_type') AS contract, count(*)
FROM job_fields GROUP BY contract;
-- how many data engineer jobs require each skill (alternatives count for each of their skills)
SELECT skill, count(DISTINCT uid) AS jobs
FROM (SELECT uid, unnest(flatten(must_have_skills::JSON::VARCHAR[][])) AS skill
      FROM job_fields WHERE target_role = 'data_engineer')
GROUP BY skill ORDER BY jobs DESC;
```

## Troubleshooting

| message | what to do |
| --- | --- |
| `Set LLM_API_KEY …` | Create `.env` from `.env.example` and add your key. |
| `HTTP 401` | The key is wrong or was deleted. |
| `HTTP 402` | No credit left on the account. |
| `HTTP 404` | Check the model name. With OpenRouter it can also mean no provider of that model supports structured answers: set `structured_output: false` or choose another model. |
| `HTTP 429` | Rate limit. Wait, raise `delay_s`, run again. |
| `Cannot reach http://localhost:11434/v1` | Ollama is not running: start the Ollama app. |
| many `answer was not JSON` | The model is too small or ignores the format: try another model, or `structured_output: false`. |
