import argparse
import sys
from pathlib import Path

import duckdb

from .budget import compare
from .config import load
from .report import line
from .runner import run


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scan_budget")
    check = parser.add_subparsers(required=True).add_parser(
        "check", help="check trusted SQL against scan budgets"
    )
    check.add_argument("manifest", type=Path)
    check.add_argument(
        "--query",
        action="append",
        metavar="ID",
        help="repeat to select multiple IDs (default: all)",
    )
    args = parser.parse_args(argv)
    try:
        cases = load(args.manifest)
    except (OSError, ValueError) as exc:
        print(f"ERROR {args.manifest}: {exc}", file=sys.stderr)
        return 2
    ids = {case.id for case in cases}
    selected = ids if args.query is None else set(args.query)
    unknown = selected - ids
    for name in sorted(unknown):
        print(f"ERROR unknown query id: {name!r}", file=sys.stderr)
    errors = len(unknown)
    passed = failed = 0
    for case in cases:
        if case.id not in selected:
            continue
        try:
            _, values = run(case)
            results = compare(case.budgets, values)
        except (OSError, ValueError, duckdb.Error) as exc:
            print(f"ERROR {case.id}: {exc}", file=sys.stderr)
            errors += 1
            continue
        for result in results:
            print(line(case.id, result))
        if all(result.passed for result in results):
            passed += 1
        else:
            failed += 1
    print(f"Queries: passed={passed} failed={failed} errors={errors}")
    return 2 if errors else int(failed > 0)
