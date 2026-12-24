# The gold set: how good is the extraction?

The gold set is 100 job ads labelled by hand. Any extraction can be scored against it: the AI, and
the **keyword baseline**, which simply takes every skill an ad names as required. The AI has to beat
the baseline before the project publishes any figure.

It has two halves of 50. The **first half** is for improving the prompt and choosing the model. The
**second half** stays unseen and is used once, for the published result.

## 1. Draw the ads (once)

```bash
uv run jobmarket collect
uv run jobmarket gold draw
```

This draws 100 ads at random, spread evenly over the four target roles and then over the sources,
with at most 10 whose title fits none of the roles and at most 3 per company. The role is only
guessed from the title here. All ads of one company are in the same half. A second draw is refused.

The files go to `data/gold/`, which Git ignores because they hold the ads' texts. Keep that folder:
without it the labels cannot be scored.

| File | What it is |
| --- | --- |
| `ads.jsonl` | the drawn ads with their texts, frozen on the day of the draw |
| `labelling.xml` | the labelling screen: `config/labelling.xml` with the skill list filled in |
| `first-half.json`, `second-half.json` | the two halves for Label Studio |

## 2. Label them in Label Studio

[Label Studio](https://labelstud.io) (Apache-2.0) runs on your own computer. It is not a dependency
of this project; `uvx` downloads it the first time (about 240 MB from PyPI, a minute or two). In
PowerShell, in the project folder:

```powershell
$env:LABEL_STUDIO_COLLECT_ANALYTICS = "false"
$env:LABEL_STUDIO_LATEST_VERSION_CHECK = "false"
uvx --python 3.12 --exclude-newer 2026-10-01 label-studio@1.23.2 start --internal-host 127.0.0.1 --data-dir data/label-studio
```

- In bash, set the two variables with `export NAME=false`. They switch off its usage reporting and its
  check for new versions. It still loads a list of tips from GitHub, which sends nothing about you or
  the ads.
- `--exclude-newer` installs its helper packages as they were when 1.23.2 came out. Without it the
  start fails with `Unknown option 'send_default_pii'`, because of a newer `sentry-sdk`.
- `--internal-host 127.0.0.1` keeps it from being reachable from the network.

Then, in the browser at <http://localhost:8080>:

1. Create an account when the page asks for one. It exists only on your computer. Untick "Get the
   latest news": it is ticked at first.
2. Create a project. Under *Data Import*, upload `data/gold/first-half.json`.
3. Under *Labeling Setup*, choose *Custom template*, then *Code*, and paste the content of
   `data/gold/labelling.xml`.
4. Label by the [labelling rules](labelling.md). Pick skills from the lists or type them and press
   Enter. Type alternatives in one line with commas: `AWS, Azure, GCP`. The number keys 1 to 9 choose
   the role and the two answers. *Submit* saves the ad and opens the next one.
5. *Export* the project as **JSON** (not JSON-MIN) into `data/gold/`.

Use a second project for the second half, later.

## 3. Add the labels to the gold set

```bash
uv run jobmarket gold labels data/gold/<the exported file>.json
```

This writes `gold/gold_set.jsonl`: the labels and a number per ad, and nothing from the ad itself, so
it can be public. It stops if an answer is missing or a typed skill is as long as a sentence. It
lists labels that look like a slip, such as a skill that is not in the ad's text, and your notes. You
can export and run it again at any time: a new label replaces the old one.

## 4. Score

```bash
uv run jobmarket gold score            # the keyword baseline
uv run jobmarket gold extract          # the AI in config.yaml reads the 50 ads (cached)
uv run jobmarket gold score --ai       # the AI next to the baseline, with the difference
```

Both commands use the first half. They touch the second half only with `--second-half`.

| Score | Meaning |
| --- | --- |
| precision | of the skills it named as must-have, how many are |
| recall | of the skills that are must-have, how many it named |
| F1 | both in one number |
| target role, asks for German, open to juniors | ads where it says the same as the label |
| "is it within reach?" | ads where it gives the same answer as the labels for someone with these skills: within reach, not within reach, or not counted because the ad names too few must-haves |

- Each skill of a group of alternatives counts for precision and recall. Whether the grouping is
  right shows in "is it within reach?".
- An ad the AI gave no usable answer for counts as wrong everywhere.
- The brackets show the **95% bootstrap interval**: the scores are calculated again for 2,000 random
  samples of the companies, with all ads of a company kept together. With 50 ads these intervals are
  wide, and that is the point of showing them.
- Below the table, `missed most` and `wrong most` name the skills behind the mistakes.

The baseline is meant to be fair. "Go", "REST", "R", "Excel" and "Spark" count only when written
like that, because "go" and "the rest" are everyday words, and "CV" is always the document.
