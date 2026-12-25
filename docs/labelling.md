# Labelling rules

How an ad of the [gold set](gold-set.md) is labelled. Read the ad's text and nothing else: not the
company's website, and not what the AI said about it. All examples here are invented.

## Skills

| The ad says | Label |
| --- | --- |
| "You bring: Python and SQL" | must-have: Python; SQL |
| "Basic knowledge of Docker is required" | must-have: Docker. The level does not matter |
| "Ideally you know dbt", "Airflow is a plus", "Kafka von Vorteil", "wünschenswert" | nice-to-have: dbt; Airflow; Kafka |
| Everything under a heading such as "Nice to have" | nice-to-have |
| "You will build pipelines with Spark", "Our stack: Kafka, Terraform" | nothing. Tasks and tech stack do not say what you must know |
| "Our stack is Python and Kafka, and you know your way around it" | must-have: Python; Kafka. Here the ad does ask for it |
| "AWS, Azure or GCP", "a cloud such as AWS or Azure", "Python and/or R" | **one** must-have with alternatives: type `AWS, Azure, GCP` as one line |
| "Python, ideally also R" | must-have: Python; nice-to-have: R |
| "a modern BI tool", "a cloud platform", with no name | nothing |

- **A skill is** a named language, framework, database, cloud, tool or technical method, such as
  Python, Snowflake, RAG, data modelling, ETL or statistics.
- **Not a skill:** soft skills, spoken languages, degrees, industries, and ways of working such as
  Scrum.
- **Broad fields** (machine learning, deep learning, LLMs, NLP, computer vision) are labelled like any
  other skill. The calculation takes them out later.
- **Do not add what is only implied.** "Pandas" does not mean that Python is labelled too.
- **Required and welcome at once:** must-have wins.
- **Names:** pick from the list if the skill is there. Otherwise type the shortest name the ad uses,
  never a sentence.

## Target role

Judge by the main work in the tasks, not only by the title.

| Role | Includes |
| --- | --- |
| Data engineer | analytics engineer, data warehouse and data platform work |
| Data analyst / BI | business intelligence, reporting, product and marketing analysts |
| Data scientist | statistics, experiments, forecasting, decision science |
| AI/ML engineer | machine learning, LLM and AI engineers, MLOps, research on AI |
| None of these | software engineers without data or AI as main work, product managers, sales, hardware |

If two roles fit, take the one that more of the tasks belong to.

## Asks for German

- **Yes:** German is needed, at any level: "German B2", "fluent German and English",
  "Deutschkenntnisse".
- **No:** "German is a plus", "German or English", "no German needed", or no word about it. An ad
  that is written in German but does not mention the language is also a No.

## Open to juniors

- **Yes:** the ad says junior, graduate, career starter, intern, trainee or working student, or asks
  for at most one year of experience ("0–2 years", "1+ years"). "(Junior) Data Engineer" and "all
  levels" are a Yes too.
- **No:** two years or more, or "first experience" without a number, or nothing about it.

## When the ad does not say

Label nothing, and choose No for German and juniors. A guess would teach us what is usual, not what
the ad says.

## Decided cases

Write an unclear case into the note field while you label. Then add the rule here with an invented
example, so that the second half is labelled the same way.

| Case (invented example) | Decision |
| --- | --- |
| | |

If a decision changes what counts as a must-have, change the field's description in
`src/jobmarket/fields.py` too: the AI has to work by the same rule.
