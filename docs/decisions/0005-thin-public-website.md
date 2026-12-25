# 0005 — A thin public website in this repository

- **Status:** accepted
- **Date:** 2026-12-22

## Context

So far the project is a tool for one person on one computer. Many people who look for AI or data
work in Germany have the same question, and few of them will install a Python package to answer
it. Lists of the most wanted skills per job title already exist elsewhere.

## Decision

- This repository also gets a small public website. `jobmarket` stays the library that collects,
  extracts and counts; the website only adds the page. The library never imports the website.
- The website answers one question: *I know these skills and want this kind of job. What should I
  learn next, and how many more jobs would that bring within reach?* The answer is a path of
  three skills. In a first test on 63 ads, one more skill hardly changed the number of jobs
  within reach, while three together did.
- It covers AI and data jobs in Germany first, in English and German.
- AI only reads job ads, before anyone visits. What a visitor enters is not sent to an AI and not
  stored.
- It shows figures of our own and names the sources with links. It shows no job ads, and the
  file it reads holds no titles, companies, links or ad texts.
- It is free: no ads, donations, accounts or tracking.
- It goes public at about 300 unique jobs, and every figure says how many jobs it rests on.
- The browser extension planned in decision 0001 is dropped. It would collect ads from LinkedIn,
  StepStone and Indeed, and so raise the problem that paused the Arbeitsagentur (decision 0004).

## Considered options

- **A separate repository.** It would keep this one a pure research tool, but split one small
  project in two and double the upkeep.
- **A list of top skills, or a job search.** Both exist already, and a job search would mean
  republishing ads that belong to others.
- **Free text or a CV read by an AI.** Easier to start with, but every visit would cost money and
  send personal data to a provider.

## Consequences

- Decision 0003 stands: the website reads a finished file and never writes to it, so no database
  server is needed for job data.
- The extraction has to tell must-have skills from nice-to-have skills, which it does not yet do.
- Published figures need a measured extraction quality first.
