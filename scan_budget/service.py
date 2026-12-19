from collections.abc import Callable, Iterable, Sequence, Sized
from dataclasses import dataclass, field
from functools import partial
from typing import Literal

import duckdb

from .assertions import AssertionResult, evaluate
from .budget import Result, compare
from .config import Case, Command, check_policy_error
from .measure import Measurement, observations, validate_headroom_percent
from .metrics import COUNTERS
from .runner import run

DiagnosticCode = Literal["manifest", "unknown_query", "input", "sql", "profile"]
Runner = Callable[[Case], tuple[Sized, dict[str, int]]]


_PUBLIC_MESSAGES = {
    "manifest": "Could not load the manifest.",
    "unknown_query": "Unknown query ID.",
    "input": "Could not use the query inputs.",
    "sql": "Could not execute the query.",
    "profile": "Could not obtain a valid scan measurement.",
}


@dataclass(frozen=True)
class Diagnostic:
    code: DiagnosticCode
    message: str
    text_detail: str = field(repr=False)


@dataclass(frozen=True)
class CaseReport:
    id: str
    status: Literal["pass", "measured", "fail", "error"]
    row_count: int | None = None
    metrics: tuple[Result, ...] | tuple[Measurement, ...] = ()
    assertions: tuple[AssertionResult, ...] = ()
    error: Diagnostic | None = None


@dataclass(frozen=True)
class RunReport:
    command: Command
    cases: tuple[CaseReport, ...]
    errors: tuple[Diagnostic, ...]

    @property
    def passed(self) -> int:
        return sum(case.status == "pass" for case in self.cases)

    @property
    def measured(self) -> int:
        return sum(case.status == "measured" for case in self.cases)

    @property
    def failed(self) -> int:
        return sum(case.status == "fail" for case in self.cases)

    @property
    def error_count(self) -> int:
        return len(self.errors) + sum(case.status == "error" for case in self.cases)

    @property
    def exit_code(self) -> int:
        return 2 if self.error_count else int(self.failed > 0)


def _diagnostic(code: DiagnosticCode, detail: str) -> Diagnostic:
    return Diagnostic(code, _PUBLIC_MESSAGES[code], detail)


def manifest_failure(exc: OSError | ValueError, mode: Command = "check") -> RunReport:
    return RunReport(mode, (), (_diagnostic("manifest", str(exc)),))


def _runner_error(exc: OSError | ValueError | duckdb.Error) -> Diagnostic:
    detail = str(exc)
    if isinstance(exc, duckdb.Error):
        return _diagnostic("sql", detail)
    # The existing runner raises ValueError for input, SQL shape and profile
    # failures. Adapt its legacy diagnostics here without changing that API.
    if isinstance(exc, ValueError):
        if detail == "sql: expected exactly one SELECT":
            return _diagnostic("sql", detail)
        if detail.startswith(
            ("cannot read DuckDB profile:", "profile does not match the executed SQL")
        ) or detail.partition(": ")[2].startswith(
            "missing or invalid profile counter "
        ):
            return _diagnostic("profile", detail)
    return _diagnostic("input", detail)


def _observe(case: Case) -> tuple[Sized, dict[str, int]]:
    # Keep the service's injected runner a one-argument observation function.
    if case.assertions.min_row_groups is not None and "row_groups" not in case.budgets:
        return run(case, requested=case.budgets.keys() | {"row_groups"})
    return run(case)


def _run_case(
    case: Case, runner: Runner, mode: Command, headroom_percent: int
) -> CaseReport:
    # A caller can pass cases loaded for measure to the check coordinator.
    if mode == "check" and (error := check_policy_error(case.budgets, case.assertions)):
        return CaseReport(case.id, "error", error=_diagnostic("input", error))
    try:
        rows, values = runner(case)
    except (OSError, ValueError, duckdb.Error) as exc:
        return CaseReport(case.id, "error", error=_runner_error(exc))
    row_count = len(rows)
    del rows
    try:
        if mode == "measure":
            assertions = evaluate(case.assertions, row_count, values)
            passed = all(result.passed for result in assertions)
            measured = observations(
                values, headroom_percent=headroom_percent, propose=passed
            )
            return CaseReport(
                case.id,
                "measured" if passed else "fail",
                row_count,
                measured,
                assertions,
            )
        metrics = tuple(compare(case.budgets, values))
        assertions = evaluate(case.assertions, row_count, values)
    except ValueError as exc:
        return CaseReport(case.id, "error", error=_diagnostic("profile", str(exc)))
    status = (
        "pass" if all(result.passed for result in (*metrics, *assertions)) else "fail"
    )
    return CaseReport(case.id, status, row_count, metrics, assertions)


def execute(
    cases: Sequence[Case],
    selected_ids: Iterable[str] | None,
    mode: Command,
    *,
    runner: Runner | None = None,
    headroom_percent: int = 0,
) -> RunReport:
    if mode == "measure":
        validate_headroom_percent(headroom_percent)
    if runner is None:
        runner = partial(run, requested=COUNTERS) if mode == "measure" else _observe
    ids = {case.id for case in cases}
    selected = ids if selected_ids is None else set(selected_ids)
    errors = tuple(
        _diagnostic("unknown_query", f"unknown query id: {name!r}")
        for name in sorted(selected - ids)
    )
    reports = tuple(
        _run_case(case, runner, mode, headroom_percent)
        for case in cases
        if case.id in selected
    )
    return RunReport(mode, reports, errors)
