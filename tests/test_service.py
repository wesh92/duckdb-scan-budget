from dataclasses import FrozenInstanceError, replace

import duckdb
import pytest

from scan_budget.budget import Result
from scan_budget.config import load
from scan_budget.service import CaseReport, RunReport, execute, manifest_failure
from tests import MANIFEST


def test_selection_and_outcomes():
    sorted_case, shuffled_case = load(MANIFEST)
    cases = (replace(sorted_case, id="broken"), shuffled_case, sorted_case)
    calls = []

    def run(case):
        calls.append(case.id)
        if case.id == "broken":
            raise duckdb.Error("raw SQL and path must stay in text diagnostics")
        values = {"row_groups": 16, "bytes_read": 246854}
        return [("discarded",)], values

    report = execute(
        cases, ["z", "shuffled", "broken", "shuffled", "a", "z"], "check", runner=run
    )

    assert isinstance(report, RunReport)
    assert report.command == "check"
    assert calls == ["broken", "shuffled"]
    broken, shuffled = report.cases
    assert isinstance(broken, CaseReport)
    assert (
        broken.id,
        broken.status,
        broken.row_count,
        broken.metrics,
        broken.assertions,
    ) == ("broken", "error", None, (), ())
    assert broken.error.code == "sql"
    assert "raw SQL and path" not in broken.error.message
    assert broken.error.text_detail == "raw SQL and path must stay in text diagnostics"
    assert shuffled == CaseReport(
        "shuffled",
        "fail",
        1,
        (Result("bytes_read", 32869, 246854, 40000), Result("row_groups", 1, 16, 2)),
        (),
        None,
    )
    assert isinstance(report.cases, tuple)
    assert isinstance(report.errors, tuple)
    assert [(error.code, error.text_detail) for error in report.errors] == [
        ("unknown_query", "unknown query id: 'a'"),
        ("unknown_query", "unknown query id: 'z'"),
    ]
    assert (report.passed, report.failed, report.error_count, report.exit_code) == (
        0,
        1,
        3,
        2,
    )
    with pytest.raises(FrozenInstanceError):
        report.command = "other"
    with pytest.raises(FrozenInstanceError):
        shuffled.status = "pass"


@pytest.mark.parametrize(
    ("groups", "expected"),
    [(2, (1, 0, 0, 0)), (3, (0, 1, 0, 1))],
)
def test_counts_and_exit_code(groups, expected):
    def run(case):
        return [(9000, 27000)], {"bytes_read": 32869, "row_groups": groups}

    report = execute(load(MANIFEST), ["sorted"], "check", runner=run)
    assert (
        report.passed,
        report.failed,
        report.error_count,
        report.exit_code,
    ) == expected


def test_zero_rows_and_missing_measurement():
    sorted_case, _ = load(MANIFEST)
    cases = (sorted_case, replace(sorted_case, id="missing-measurement"))

    def run(case):
        return [], {"row_groups": 0, "bytes_read": 0} if case.id == "sorted" else {}

    report = execute(cases, None, "check", runner=run)
    passed, missing = report.cases
    assert (passed.status, passed.row_count) == ("pass", 0)
    assert [result.actual for result in passed.metrics] == [0, 0]
    assert (missing.status, missing.row_count, missing.metrics, missing.assertions) == (
        "error",
        None,
        (),
        (),
    )
    assert missing.error.code == "profile"
    assert (report.passed, report.failed, report.error_count, report.exit_code) == (
        1,
        0,
        1,
        2,
    )


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (OSError("private/fixture"), "input"),
        (ValueError("fixture: private/fixture"), "input"),
        (ValueError("sql: private/query.sql"), "input"),
        (ValueError("sql: expected exactly one SELECT"), "sql"),
        (ValueError("cannot read DuckDB profile: private/profile.json"), "profile"),
        (ValueError("profile does not match the executed SQL"), "profile"),
        (
            ValueError(
                "bytes_read: missing or invalid profile counter io.total_bytes_read"
            ),
            "profile",
        ),
    ],
)
def test_expected_case_errors(exc, code):
    def run(case):
        raise exc

    report = execute(load(MANIFEST), ["sorted"], "check", runner=run)
    (case,) = report.cases
    assert case.status == "error"
    assert case.error.code == code
    assert case.error.text_detail == str(exc)
    assert case.error.text_detail not in case.error.message
    assert report.errors == ()


def test_manifest_error():
    report = manifest_failure(ValueError("private/manifest.toml"))
    assert report.command == "check"
    assert report.cases == ()
    (error,) = report.errors
    assert error.code == "manifest"
    assert error.text_detail == "private/manifest.toml"
    assert error.text_detail not in error.message
    assert (report.passed, report.failed, report.error_count, report.exit_code) == (
        0,
        0,
        1,
        2,
    )
