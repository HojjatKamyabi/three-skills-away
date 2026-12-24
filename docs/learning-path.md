# The learning path

`jobmarket path` answers one question: *I know these skills and want this kind of job. What should
I learn next, and how many more jobs would that bring within reach?*

```bash
uv run jobmarket path --role data-engineer --know python,sql
```

An invented answer:

```text
Data engineer, known skills: Python, SQL
Based on 140 jobs first seen in the last 90 days, data up to 2026-12-22.

               jobs within reach
now             10 of 100
1. CI/CD        14 of 100  +6 jobs
2. Docker       24 of 100  +14 jobs
3. Kubernetes   38 of 100  +19 jobs

 35 of 100 ask for German
 12 of 100 are written in German and do not mention it
  8 of 100 are open to juniors

Too broad to be a step, but also expected (of 100): Machine learning (20), LLMs (9)
```

The roles are `data-engineer`, `data-analyst` (includes BI), `data-scientist` and
`ai-ml-engineer`. The jobs have to be collected and read by the AI first (`jobmarket collect`, then
`jobmarket extract`).

## What the words mean

- **Counted job:** a job that was first seen in the last 90 days, has one of the four roles, and
  names at least two must-have skills that are not broad. The same job on two sources counts once.
- **Within reach:** you know at least half of the job's must-have skills. Nice-to-have skills play
  no part.
- **Alternative skills:** "AWS, Azure or GCP" is one must-have skill, met by any of the three.
- **Broad skills:** machine learning, deep learning, LLMs, NLP and computer vision are whole fields
  and not a next step. They are left out of the calculation and named apart. "RAG or LLMs" counts
  as RAG.
- **Asks for German:** the ad says so, at any level. The second figure counts ads written in German
  that do not say whether German is needed.
- **Open to juniors:** the ad says junior, graduate, intern or working student, or asks for at most
  one year of experience. An ad that says nothing does not count.

## How the steps are chosen

Each step is the skill that brings the most jobs within reach, given everything known up to then.
If skills tie, it is the one that raises the average share of must-haves met the most, then the
first in the alphabet. So the same question on the same data always gives the same answer.

- A step can bring **no job on its own**, when every remaining job lacks two skills or more. It is
  then the skill that gets you closest, and the answer says so.
- There are **fewer than three steps** when every job is within reach before that.
- A role with **fewer than 50 counted jobs** gets no figures. The command says how many there are,
  and why other jobs were left out.
- A known skill that changes nothing is named, with the reason: too broad, not a skill we know, or
  not required by any of these jobs.

The numbers in these rules are settings under `learning_path` in `config/config.yaml`.

## In Python

The calculation is one function without a database, a network or a clock:

```python
from datetime import datetime

from jobmarket.config import load_config
from jobmarket.learning_path import counted_jobs, learning_path
from jobmarket.skills import SkillMap
from jobmarket.store import Store

config = load_config()
skills = SkillMap.load(config.llm.skills_file)
with Store(config.storage.database) as store:
    jobs, left_out = counted_jobs(store, skills, config.learning_path, now=datetime(2026, 12, 22))
answer = learning_path("data_engineer", ["Python", "SQL"], jobs, skills, config.learning_path)
```

`answer.figures` is `None` when there are too few jobs. All its figures are numbers of jobs out of
`answer.basis`; `per_100` turns them into "of 100".

## What the figures do not say

They rest on what the AI read in the ads, and it makes mistakes. How often is measured on
[hand-labelled ads](gold-set.md). The jobs come from the sources in this project, which are not the whole German
market.
