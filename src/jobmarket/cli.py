"""Command line: `jobmarket collect | load | stats | extract | skills | path | gold | app`.

Add --help to any of them.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from jobmarket import __version__
from jobmarket.config import DEFAULT_CONFIG, Config, load_config
from jobmarket.fields import TARGET_ROLES, clean_list
from jobmarket.pipeline import collect, load
from jobmarket.raw import read_manifest
from jobmarket.store import SchemaMismatch, Store
from jobmarket.text import company_key

log = logging.getLogger("jobmarket")


def open_store(config: Config) -> Store:
    """Open the database. If it was made by an older version, rebuild it from the raw files."""
    path = config.storage.database
    try:
        return Store(path)
    except SchemaMismatch:
        log.warning("The database format changed: rebuilding %s from the raw files...", path)
        for old in (path, path.with_name(path.name + ".wal")):
            old.unlink(missing_ok=True)
        store = Store(path)
        load(store, config.storage.raw_dir)
        print("Rebuilt. Run `jobmarket extract` to restore extracted fields from the LLM cache.")
        return store


def cmd_collect(args, config) -> int:
    run_dir = collect(config)
    print(f"Saved raw data to {run_dir}")
    print_run(read_manifest(run_dir))
    if not args.no_load:
        cmd_load(args, config)
    return 0


def print_run(manifest: dict) -> None:
    """Jobs per source, and every source that failed or was cut short."""
    for name, result in manifest["sources"].items():
        print(f"{name:<16}{result['records']:>5} matching jobs")
        if result["error"]:
            print(f"  FAILED: {result['error']}")
        if result["incomplete"]:
            print(f"  INCOMPLETE: {result['incomplete']}")


def cmd_load(args, config) -> int:
    with open_store(config) as store:
        loaded = load(store, config.storage.raw_dir, rebuild=getattr(args, "rebuild", False))
        for run_id, count in loaded.items():
            print(f"Loaded run {run_id}: {count} jobs")
        if not loaded:
            print("Nothing new to load.")
        print_stats(store)
    return 0


def cmd_stats(args, config) -> int:
    with open_store(config) as store:
        print_stats(store)
        done = store.con.execute("SELECT count(*) FROM extractions").fetchone()[0]
        print(f"\nJobs with extracted fields: {done}")
    return 0


def print_stats(store: Store) -> None:
    rows = store.counts()
    print(f"\n{'source':<16}{'jobs':>7}{'unique':>8}  first seen  last seen")
    for source, jobs, unique, first, last in rows:
        print(f"{source:<16}{jobs:>7}{unique:>8}  {first}  {last}")
    if not rows:
        print("(no jobs yet)")


def cmd_extract(args, config) -> int:
    from jobmarket.extract import ExtractionStopped, run_extract

    llm = config.llm
    print(f"Provider: {llm.provider} ({llm.url}), model: {llm.model}")
    with open_store(config) as store:
        try:
            c = run_extract(store, llm, limit=args.limit, dry_run=args.dry_run)
        except ExtractionStopped as err:
            print(f"Stopped: {err}")
            return 1
    print_counts(c, args, "unique jobs")
    return 0


def print_counts(c, args, what: str) -> None:
    print(f"{c.jobs} {what}: {c.from_cache} from cache, {c.new} newly extracted, "
          f"{c.failed} failed, {c.not_done} still to do.")  # fmt: skip
    if args.dry_run:
        print(f"Dry run: {c.not_done} LLM calls would be made.")
    if c.dropped:
        most = ", ".join(f"{name} ({n})" for name, n in c.dropped.most_common(10))
        print(f"{c.dropped.total()} skills dropped because their ad does not contain them: {most}")
    for failure in c.failures[:10]:
        print(f"  failed: {failure}")


def cmd_skills(args, config) -> int:
    from jobmarket.skills import SkillMap

    skills = SkillMap.load(config.llm.skills_file)
    counts: Counter[str] = Counter()
    required: Counter[str] = Counter()
    with open_store(config) as store:
        for named, must_have in store.con.execute(
            "SELECT skills, must_have_skills FROM job_fields WHERE skills IS NOT NULL"
        ).fetchall():
            counts.update(json.loads(named))
            required.update({name for group in json.loads(must_have or "[]") for name in group})
    if not counts:
        print("No extracted skills yet. Run `jobmarket extract` first.")
        return 0
    print(f"{'skill':<30}{'jobs':>6}{'must-have':>11}  in skills.yaml")
    for name, n in counts.most_common(args.top):
        listed = "yes" if skills.is_known(name) else "NO - consider adding"
        listed += ", broad" if name in skills.broad else ""
        print(f"{name:<30}{n:>6}{required[name]:>11}  {listed}")
    return 0


ROLE_NAMES = {
    "data_engineer": "data engineer",
    "data_analyst": "data analyst / BI",
    "data_scientist": "data scientist",
    "ai_ml_engineer": "AI/ML engineer",
}


def cmd_path(args, config) -> int:
    from jobmarket.learning_path import counted_jobs, learning_path
    from jobmarket.skills import SkillMap

    skills, rules = SkillMap.load(config.llm.skills_file), config.learning_path
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with open_store(config) as store:
        jobs, left_out = counted_jobs(store, skills, rules, now)
        newest = store.con.execute("SELECT max(last_seen)::DATE FROM jobs").fetchone()[0]
    role = args.role.replace("-", "_")
    answer = learning_path(role, clean_list(args.know), jobs, skills, rules)
    if answer.figures:
        print_path(answer, rules.max_age_days, newest)
        return 0
    print(f"Not enough jobs yet for {ROLE_NAMES[role]}: {answer.basis} counted jobs, "
          f"at least {rules.min_jobs} are needed.")  # fmt: skip
    if left_out:
        print("Jobs that were not counted, for any role:")
        for reason, n in left_out.most_common():
            print(f"{n:>6}  {reason}")
    if left_out["not read by the AI yet"]:
        print("Run `jobmarket extract` to have the AI read them.")
    return 0


def print_path(answer, max_age_days: int, newest) -> None:
    from jobmarket.learning_path import per_100

    figures, role = answer.figures, ROLE_NAMES[answer.role]

    def of_100(jobs: int) -> str:
        return f"{per_100(jobs, answer.basis):>3} of 100"

    known = ", ".join(answer.known) or "none"
    print(f"{role[0].upper()}{role[1:]}, known skills: {known}")
    print(f"Based on {answer.basis} jobs first seen in the last {max_age_days} days, "
          f"data up to {newest}.\n")  # fmt: skip
    width = max(len(step.skill) for step in figures.steps) + 3 if figures.steps else 3
    print(f"{'':<{width}}  jobs within reach")
    print(f"{'now':<{width}}  {of_100(figures.within_reach)}")
    before = figures.within_reach
    for number, step in enumerate(figures.steps, start=1):
        gain = step.within_reach - before
        note = f"+{gain} job{'s' if gain > 1 else ''}" if gain else "none on its own"
        print(f"{f'{number}. {step.skill}':<{width}}  {of_100(step.within_reach)}  {note}")
        before = step.within_reach
    if before == answer.basis:
        print("All of these jobs are within reach" + (" then." if figures.steps else " already."))

    print(f"\n{of_100(figures.asks_german)} ask for German")
    print(f"{of_100(figures.german_not_mentioned)} are written in German and do not mention it")
    print(f"{of_100(figures.open_to_juniors)} are open to juniors")
    if figures.broad:
        broad = ", ".join(f"{name} ({per_100(n, answer.basis)})" for name, n in figures.broad)
        print(f"\nToo broad to be a step, but also expected (of 100): {broad}")
    reasons = {
        "broad": "too broad",
        "unknown": "not a skill we know, check the spelling",
        "not asked for": f"no {role} job here requires it",
    }
    if answer.not_counted:
        print("\nKnown skills that do not count here:")
    for skill in answer.not_counted:
        print(f"  {skill.skill}: {reasons[skill.reason]}")


def cmd_gold(args, config) -> int:
    from jobmarket.gold import GoldError

    try:
        return args.gold_func(args, config)
    except GoldError as err:
        print(err)
        return 1


def gold_draw(args, config) -> int:
    from jobmarket.baseline import title_role
    from jobmarket.gold import HALVES, draw
    from jobmarket.skills import SkillMap

    with open_store(config) as store:
        ads = draw(store, SkillMap.load(config.llm.skills_file), config.gold)
    print(f"Drew {len(ads)} ads into {config.gold.folder}. The role is guessed from the title.\n")
    print(f"{'half':<8}{'ads':>5}  " + "  ".join(ROLE_NAMES.values()) + "  other")
    for half in HALVES:
        roles = Counter(title_role(ad.title) for ad in ads if ad.half == half)
        cells = [(name, roles[role]) for role, name in ROLE_NAMES.items()]
        cells.append(("other", roles[None]))
        print(f"{half:<8}{roles.total():>5}  " + "  ".join(f"{n:>{len(k)}}" for k, n in cells))
    sources = Counter(ad.uid.split(":")[0] for ad in ads)
    print("\nSources: " + ", ".join(f"{name} {n}" for name, n in sources.most_common()))
    print(f"\nLabel {config.gold.folder / 'first-half.json'} first. docs/gold-set.md says how.")
    return 0


def gold_labels(args, config) -> int:
    from jobmarket.gold import GoldError, add_labels, read_drawn, read_export
    from jobmarket.skills import SkillMap

    try:
        tasks = json.loads(args.export.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise GoldError(f"Cannot read {args.export}: {err}") from err
    if not isinstance(tasks, list):
        raise GoldError(f"{args.export} is not an export of a Label Studio project.")
    ads = read_drawn(config.gold)
    export = read_export(tasks, ads, SkillMap.load(config.llm.skills_file))
    labels = add_labels(config.gold, export.labels)
    print(f"{len(export.labels)} labels read from {args.export.name}.")
    if export.not_labelled:
        print(f"Skipped or without a label: {', '.join(export.not_labelled)}")
    # Counted from the drawn ads: Label Studio leaves ads without a label out of its export.
    drawn, done = Counter(ad.half for ad in ads), Counter(label.half for label in labels)
    print(f"{config.gold.labels_file} now has labels for "
          f"{done['first']} of {drawn['first']} ads of the first half and "
          f"{done['second']} of {drawn['second']} of the second.")  # fmt: skip
    for title, lines in (("Please check", export.to_check), ("Your notes", export.notes)):
        if lines:
            print(f"\n{title}:")
            print("\n".join(f"  {line}" for line in lines))
    return 0


def gold_ads(args, config):
    """The drawn ads of the half that was asked for: the first, unless --second-half is given."""
    from jobmarket.gold import read_drawn

    half = "second" if args.second_half else "first"
    return half, {ad.ad: ad for ad in read_drawn(config.gold) if ad.half == half}


def gold_extract(args, config) -> int:
    from jobmarket.extract import ExtractionStopped, Reader, read_ads

    half, ads = gold_ads(args, config)
    llm = config.llm
    print(f"Provider: {llm.provider} ({llm.url}), model: {llm.model}")
    rows = [(ad.ad, ad.title, ad.description) for ad in ads.values()]
    try:
        c = read_ads(rows, Reader(llm), limit=args.limit, dry_run=args.dry_run)
    except ExtractionStopped as err:
        print(f"Stopped: {err}")
        return 1
    print_counts(c, args, f"ads of the {half} half")
    return 0


def gold_score(args, config) -> int:
    from jobmarket.baseline import keyword_facts
    from jobmarket.extract import Reader
    from jobmarket.facts import facts_from_answer
    from jobmarket.gold import GoldError, read_labels
    from jobmarket.learning_path import NEEDED_FIELDS
    from jobmarket.score import score
    from jobmarket.skills import SkillMap

    half, ads = gold_ads(args, config)
    labels = [label for label in read_labels(config.gold) if label.half == half]
    if not labels:
        raise GoldError(f"There are no labels for the {half} half yet. See docs/gold-set.md.")
    skills = SkillMap.load(config.llm.skills_file)
    titles = ["keyword baseline"]
    extractions = [{ad.ad: keyword_facts(ad.title, ad.description, skills) for ad in ads.values()}]
    if args.ai:
        missing = NEEDED_FIELDS - set(config.llm.fields)
        if missing:
            raise GoldError(f"The AI is not asked for these fields: {', '.join(sorted(missing))}. "
                            "Add them to llm.fields in config/config.yaml.")  # fmt: skip
        reader, answers = Reader(config.llm), {}
        for ad in ads.values():
            text = reader.text(ad.title, ad.description)
            entry = reader.cached(text)
            answers[ad.ad] = entry and facts_from_answer(entry["data"], text, skills)
        if not any(answers.values()):
            raise GoldError(f"{config.llm.model} has not read these ads with the current prompt. "
                            "Run `jobmarket gold extract` first.")  # fmt: skip
        titles.append(config.llm.model.split("/")[-1])
        extractions.append(answers)
    companies = {ad.ad: company_key(ad.company) or ad.ad for ad in ads.values()}
    report = score(labels, extractions, companies, skills, config.learning_path)
    print(f"Gold set, {half} half: {len(labels)} of {len(ads)} ads are labelled.")
    print_scores(report, titles, len(labels))
    return 0


def print_scores(report, titles: list[str], ads: int) -> None:
    from jobmarket.score import F1, GERMAN, JUNIORS, KNOWN_SKILLS, PRECISION, RECALL, ROLE

    columns = [*report.scores, *([report.differences] if report.differences else [])]
    heads = [*titles, *(["difference"] if report.differences else [])]
    width = max(20, *(len(head) + 2 for head in heads))

    def cell(result, signed: bool) -> str:
        if result.value is None or result.low is None:
            return "-"
        sign = "+" if signed else ""
        numbers = (result.value, result.low, result.high)
        value, low, high = (f"{round(100 * number):{sign}d}" for number in numbers)
        return f"{value} ({low} to {high})"

    def row(name: str, key) -> None:
        cells = [cell(c[key], signed=c is report.differences) for c in columns]
        print(f"  {name:<52}" + "".join(f"{text:>{width}}" for text in cells))

    print("In percent, with the 95% bootstrap interval.\n")
    print(f"{'Must-have skills':<54}" + "".join(f"{head:>{width}}" for head in heads))
    for name in (PRECISION, RECALL, F1):
        row(name, name)
    print("Right about")
    for name in (ROLE, GERMAN, JUNIORS):
        row(name, name)
    print('Same answer to "is it within reach?" for someone who knows')
    for known in KNOWN_SKILLS:
        row(", ".join(known), known)
    for title, missed, wrong, silent in zip(
        titles, report.missed, report.wrong, report.no_answer, strict=True
    ):
        print(f"\n{title}")
        if silent:
            print(f"  no usable answer for {silent} of {ads} ads, counted as wrong")
        for what, names in (("missed most", missed), ("wrong most", wrong)):
            if names:
                top = sorted(names.items(), key=lambda item: (-item[1], item[0]))[:8]
                print(f"  {what}: " + ", ".join(f"{name} ({n})" for name, n in top))


def cmd_app(args, config) -> int:
    open_store(config).close()  # rebuilds an outdated database before the dashboard reads it
    app = Path(__file__).with_name("app.py")
    env = {**os.environ, "JOBMARKET_DB": str(config.storage.database)}
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)], env=env)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobmarket", description=__doc__)
    parser.add_argument("--version", action="version", version=f"jobmarket {__version__}")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="YAML settings file")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug messages")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("collect", help="fetch new jobs from all enabled sources")
    p.add_argument("--no-load", action="store_true", help="only save raw files")
    p.set_defaults(func=cmd_collect)

    p = commands.add_parser("load", help="load raw runs into the database")
    p.add_argument("--rebuild", action="store_true", help="rebuild the database from all runs")
    p.set_defaults(func=cmd_load)

    commands.add_parser("stats", help="show jobs per source").set_defaults(func=cmd_stats)

    p = commands.add_parser("extract", help="extract fields from each job with an LLM")
    p.add_argument("--limit", type=int, help="make at most this many new LLM calls")
    p.add_argument("--dry-run", action="store_true", help="only count the calls that are needed")
    p.set_defaults(func=cmd_extract)

    p = commands.add_parser("skills", help="most frequent skills and which are in skills.yaml")
    p.add_argument("--top", type=int, default=40, help="how many skills to list")
    p.set_defaults(func=cmd_skills)

    p = commands.add_parser("path", help="which skills to learn next for a target role")
    roles = [role.replace("_", "-") for role in TARGET_ROLES]
    p.add_argument("--role", required=True, choices=roles, help="the kind of job you want")
    p.add_argument("--know", default="", metavar="SKILLS",
                   help="skills you know, separated by commas, for example python,sql")  # fmt: skip
    p.set_defaults(func=cmd_path)

    p = commands.add_parser("gold", help="measure the extraction against hand-labelled ads")
    p.set_defaults(func=cmd_gold)
    steps = p.add_subparsers(dest="step", required=True)
    p = steps.add_parser("draw", help="draw the 100 ads to label, once")
    p.set_defaults(gold_func=gold_draw)
    p = steps.add_parser("labels", help="add the labels of a Label Studio export to the gold set")
    p.add_argument("export", type=Path, help="the project, exported as JSON")
    p.set_defaults(gold_func=gold_labels)
    second = "use the second half, which stays unseen until the final test"
    p = steps.add_parser("extract", help="have the AI read the drawn ads")
    p.add_argument("--limit", type=int, default=None, help="make at most this many LLM calls")
    p.add_argument("--dry-run", action="store_true", help="count the LLM calls, make none")
    p.add_argument("--second-half", action="store_true", help=second)
    p.set_defaults(gold_func=gold_extract)
    p = steps.add_parser("score", help="score the keyword baseline, and the AI with --ai")
    p.add_argument("--ai", action="store_true", help="also score the model in config.yaml")
    p.add_argument("--second-half", action="store_true", help=second)
    p.set_defaults(gold_func=gold_score)

    commands.add_parser("app", help="open the dashboard").set_defaults(func=cmd_app)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not args.config.exists():
        parser.error(f"settings file not found: {args.config} (run from the project folder)")
    return args.func(args, load_config(args.config))
