import argparse
import re
import sys
from pathlib import Path

from .config import Case, Command, load
from .json_report import render as render_json
from .measure import validate_headroom_percent
from .report import text
from .service import execute, manifest_failure


def _headroom_percent(value: str) -> int:
    try:
        percent = int(value) if re.fullmatch(r"[+-]?[0-9]+", value) else None
        return validate_headroom_percent(percent)
    except ValueError:
        raise argparse.ArgumentTypeError("expected an integer from 0 to 100") from None


def _add_query_args(command: argparse.ArgumentParser) -> None:
    command.add_argument("manifest", type=Path)
    command.add_argument("--format", choices=("text", "json"), default="text")
    command.add_argument(
        "--query",
        action="append",
        metavar="ID",
        help="repeat to select multiple IDs (default: all)",
    )


def _validate_json_integers(cases: list[Case], mode: Command) -> None:
    # TOML accepts non-decimal integers that can exceed Python's decimal
    # conversion limit. Probe JSON-bound values without changing that limit.
    for case in cases:
        if mode == "check":
            for limits in case.budgets.values():
                str(limits["baseline"])
                str(limits["max"])
        for value in (case.assertions.expected_rows, case.assertions.min_row_groups):
            if value is not None:
                str(value)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scan_budget")
    commands = parser.add_subparsers(dest="command", required=True)
    _add_query_args(
        commands.add_parser("check", help="check trusted SQL against scan budgets")
    )
    measure = commands.add_parser(
        "measure", help="measure trusted SQL and suggest budgets for review"
    )
    _add_query_args(measure)
    measure.add_argument(
        "--headroom-percent",
        type=_headroom_percent,
        default=0,
        metavar="N",
        help="integer headroom for proposed maxima, 0 to 100 (default: 0)",
    )
    args = parser.parse_args(argv)
    try:
        try:
            cases = load(args.manifest, mode=args.command)
        except RecursionError:
            if args.format != "json":
                raise
            raise ValueError("manifest nesting is too deep") from None
        if args.format == "json":
            _validate_json_integers(cases, args.command)
    except (OSError, ValueError) as exc:
        report = manifest_failure(exc, args.command)
    else:
        report = execute(
            cases,
            args.query,
            args.command,
            headroom_percent=getattr(args, "headroom_percent", 0),
        )
    if args.format == "json":
        # Keep the wire encoding and line ending independent of the console locale.
        sys.stdout.buffer.write(render_json(report).encode("utf-8"))
    else:
        streams = {"stdout": sys.stdout, "stderr": sys.stderr}
        for stream, message in text(report, args.manifest):
            print(message, file=streams[stream])
    return report.exit_code
