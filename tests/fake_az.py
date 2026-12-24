"""A stand-in for the Azure CLI, for the tests of deploy/daily.py: a local folder is the container.

It knows the four `az storage blob` commands the script uses, with the options and the defaults of
Microsoft's reference; anything else is an error, as with the real one. $FAKE_AZ_FOLDER is the
container. Every call is noted in $FAKE_AZ_LOG; the upload with the number $FAKE_AZ_BREAK_AT fails.
"""

import argparse
import fnmatch
import json
import os
import shutil
import sys
from pathlib import Path


def fail(message: str) -> None:
    sys.exit(f"ERROR: {message}")


def flag(value: str) -> bool:
    return {"true": True, "false": False}[value]


def main(argv: list[str]) -> str:
    """Run one command and return what it prints; an error ends in SystemExit."""
    folder, log = Path(os.environ["FAKE_AZ_FOLDER"]), Path(os.environ["FAKE_AZ_LOG"])
    parser = argparse.ArgumentParser(prog="az", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    options = {
        "list": ["--container-name", "--num-results", "--query"],
        "download": ["--container-name", "--name", "--file"],
        "download-batch": ["--source", "--destination", "--pattern"],
        "upload": ["--container-name", "--name", "--file"],
    }
    for command, required in options.items():
        p = commands.add_parser(command, allow_abbrev=False)
        for option in [*required, "--account-name"]:
            p.add_argument(option, required=True)
        p.add_argument("--auth-mode", choices=["login"], required=True)  # no account keys
        p.add_argument("--only-show-errors", action="store_true")
        p.add_argument("--output", choices=["none", "tsv"], required=True)
        if command != "list":
            p.add_argument("--no-progress", action="store_true")
            p.add_argument("--overwrite", type=flag, default=command == "download")

    if argv[:2] != ["storage", "blob"]:
        fail(f"not a storage command: {argv[:2]}")
    args = parser.parse_args(argv[2:])
    if (args.source if args.command == "download-batch" else args.container_name) != "jobs":
        fail("ContainerNotFound")

    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    uploads = sum(json.loads(call)[0] == "upload" for call in calls)
    note = [args.command, getattr(args, "name", None) or getattr(args, "pattern", None)]
    with open(log, "a", encoding="utf-8") as file:
        file.write(json.dumps(note) + "\n")

    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    if args.command == "list":
        if (args.num_results, args.query, args.output) != ("*", "[].name", "tsv"):
            fail("this stand-in lists all names only")
        return "\n".join(names) + "\n"
    elif args.command == "download":
        if args.name not in names:
            fail("BlobNotFound")
        shutil.copyfile(folder / args.name, args.file)
    elif args.command == "download-batch":
        if not Path(args.destination).is_dir():
            fail("the destination is not a folder")
        for name in fnmatch.filter(names, args.pattern):
            target = Path(args.destination, name)
            if target.exists() and not args.overwrite:
                fail(f"{name} already exists")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / name, target)
    elif args.command == "upload":
        if uploads + 1 == int(os.environ.get("FAKE_AZ_BREAK_AT", 0)):
            fail("the connection broke")
        if args.name in names and not args.overwrite:
            fail("The specified blob already exists.")
        target = folder / args.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.file, target)
    return ""


if __name__ == "__main__":
    sys.stdout.write(main(sys.argv[1:]))
