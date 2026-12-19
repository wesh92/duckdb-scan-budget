from dataclasses import replace

import pytest

from scan_budget.assertions import AssertionResult, Assertions, evaluate
from scan_budget.config import load
from scan_budget.service import execute
from tests import MANIFEST


def test_only_configured_rules_are_emitted():
    assert evaluate(Assertions(), 0, {}) == ()
    assert evaluate(Assertions(expected_rows=0), 0, {}) == (
        AssertionResult("expected_rows", "eq", 0, 0, True),
    )
    assert evaluate(Assertions(min_row_groups=0), 1, {"row_groups": 0}) == (
        AssertionResult("min_row_groups", "gte", 0, 0, True),
    )


def test_cardinality_is_exact_and_minimum_inclusive():
    rules = Assertions(expected_rows=8, min_row_groups=1)
    assert evaluate(rules, 8, {"row_groups": 1}) == (
        AssertionResult("expected_rows", "eq", 8, 8, True),
        AssertionResult("min_row_groups", "gte", 1, 1, True),
    )
    assert evaluate(rules, 9, {"row_groups": 2}) == (
        AssertionResult("expected_rows", "eq", 8, 9, False),
        AssertionResult("min_row_groups", "gte", 1, 2, True),
    )


@pytest.mark.parametrize("bad_counter", [{}, {"row_groups": False}, {"row_groups": -1}])
def test_missing_or_invalid_group_evidence_is_an_error(bad_counter):
    sorted_case, _ = load(MANIFEST)
    case = replace(
        sorted_case,
        budgets={"bytes_read": sorted_case.budgets["bytes_read"]},
        assertions=Assertions(expected_rows=8, min_row_groups=1),
    )
    calls = []

    def run(selected):
        calls.append(selected.id)
        if selected.id == "sorted":
            return [], {"bytes_read": 0, **bad_counter}
        return [], {"bytes_read": 0, "row_groups": 0}

    report = execute((case, replace(case, id="next")), None, "check", runner=run)
    missing, failed = report.cases
    assert calls == ["sorted", "next"]
    assert (missing.status, missing.row_count, missing.metrics, missing.assertions) == (
        "error",
        None,
        (),
        (),
    )
    assert missing.error is not None and missing.error.code == "profile"
    assert (failed.status, failed.row_count) == ("fail", 0)
    assert [result.passed for result in failed.assertions] == [False, False]
    assert (report.error_count, report.failed, report.exit_code) == (1, 1, 2)
