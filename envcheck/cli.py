import argparse
import json
import sys

from . import __version__
from .check import UsageError, check_repo


def build_parser():
    parser = argparse.ArgumentParser(
        prog="envcheck",
        description="Compare the environment variables your code reads with your .env.example.",
    )
    parser.add_argument("repo", nargs="?", default=".", help="repo folder to check (default: current folder)")
    parser.add_argument("--example", metavar="FILE", help="example env file (default: .env.example, .env.sample or .env.template in the repo)")
    parser.add_argument("--ignore-dir", action="append", default=[], metavar="NAME", help="skip folders with this name (repeatable)")
    parser.add_argument("--ignore-var", action="append", default=[], metavar="NAME", help="never report this variable (repeatable)")
    parser.add_argument("--strict", action="store_true", help="also fail when .env.example lists a variable the code never reads")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--version", action="version", version="envcheck " + __version__)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = check_repo(args.repo, args.example, args.ignore_dir, args.ignore_var)
    except UsageError as error:
        print("envcheck: %s" % error, file=sys.stderr)
        return 2

    problems = len(result["undocumented"]) + (len(result["unused"]) if args.strict else 0)
    result["problems"] = problems

    if args.json:
        print(json.dumps(result, indent=2))
        return 1 if problems else 0

    if result["example"] is None:
        print("no .env.example, .env.sample or .env.template found; %d variable(s) read in code" % result["read_in_code"])
        result["example"] = ".env.example"
    else:
        print("%s: %d variable(s) listed, %d read in code" % (result["example"], result["documented"], result["read_in_code"]))
    for item in result["undocumented"]:
        extra = "" if item["reads"] == 1 else " (+%d more read(s))" % (item["reads"] - 1)
        print("  [missing] %s  ->  read at %s:%d but not listed in %s%s" % (item["name"], item["file"], item["line"], result["example"], extra))
    for item in result["unused"]:
        label = "unused" if args.strict else "note"
        print("  [%s] %s  ->  listed at line %d but never read in code" % (label, item["name"], item["line"]))
    if problems:
        print("%d problem(s) found" % problems)
        return 1
    if result["read_in_code"] == 0:
        print("OK: the code reads no environment variables")
    else:
        print("OK: every variable the code reads is listed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
