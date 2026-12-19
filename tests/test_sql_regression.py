import subprocess
import sys
from pathlib import Path

import pytest

from scan_budget.assertions import Assertions
from scan_budget.config import load
from scan_budget.runner import run

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SQL_REGRESSION = EXAMPLES / "sql-regression.toml"


def test_sql_only_signal():
    direct, cast = load(SQL_REGRESSION)
    sorted_case, _ = load(EXAMPLES / "scan-budget.toml")
    assert (direct.id, cast.id) == ("direct", "cast_filter")
    assert direct.sql == sorted_case.sql
    assert cast.sql == EXAMPLES / "queries/cast-filter.sql"
    for case in (direct, cast):
        assert (case.fixture, case.sha256, case.relation) == (
            sorted_case.fixture,
            sorted_case.sha256,
            sorted_case.relation,
        )
        assert case.budgets == {"row_groups": {"baseline": 1, "max": 2}}
        assert case.assertions == Assertions(expected_rows=8, min_row_groups=1)

    expected = [(i, 3 * i) for i in range(9000, 9008)]
    for trial, order in enumerate(((direct, cast), (cast, direct), (direct, cast)), 1):
        for case in order:
            rows, counters = run(case, requested={"row_groups", "bytes_read"})
            groups = counters["row_groups"]
            print(
                f"SQL regression trial {trial} {case.id}: "
                f"groups={groups} bytes={counters['bytes_read']}"
            )
            assert rows == expected
            if case is direct:
                assert groups == 1
            else:
                assert groups > 2


@pytest.mark.parametrize(("query", "exit_code"), [("direct", 0), ("cast_filter", 1)])
def test_sql_only_cli_verdict(query, exit_code):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scan_budget",
            "check",
            str(SQL_REGRESSION),
            "--query",
            query,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == exit_code, (result.stdout, result.stderr)
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert f"PASS {query} assertion expected_rows eq expected=8 actual=8" in lines
    assert any(
        line.startswith(f"PASS {query} assertion min_row_groups gte expected=1 actual=")
        for line in lines
    )
    failures = [line for line in lines if line.startswith("FAIL ")]
    if query == "cast_filter":
        (failure,) = failures
        assert failure.startswith("FAIL cast_filter row_groups (groups) baseline=1 ")
        assert failure.endswith(" limit=2")
        assert lines[-1] == "Queries: passed=0 failed=1 errors=0"
    else:
        assert not failures
        assert lines[-1] == "Queries: passed=1 failed=0 errors=0"
