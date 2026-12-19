from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from .budget import Result

if TYPE_CHECKING:
    from .assertions import AssertionResult
    from .measure import Measurement
    from .service import CaseReport, RunReport

UNITS = {"row_groups": "groups", "bytes_read": "bytes"}
TextLine = tuple[Literal["stdout", "stderr"], str]


def line(query_id: str, result: Result) -> str:
    verdict = "PASS" if result.passed else "FAIL"
    return (
        f"{verdict} {query_id} {result.metric} ({UNITS[result.metric]}) "
        f"baseline={result.baseline} actual={result.actual} "
        f"delta={result.delta:+d} limit={result.limit}"
    )


def assertion_line(query_id: str, result: AssertionResult) -> str:
    verdict = "PASS" if result.passed else "FAIL"
    return (
        f"{verdict} {query_id} assertion {result.name} {result.operator} "
        f"expected={result.expected} actual={result.actual}"
    )


def _measure_text(case: CaseReport) -> Iterator[TextLine]:
    metrics = cast("tuple[Measurement, ...]", case.metrics)
    for rule in case.assertions:
        yield "stderr", assertion_line(case.id, rule)
    if case.status == "fail":
        for metric in metrics:
            yield (
                "stderr",
                f"{case.id} {metric.metric} ({UNITS[metric.metric]}) actual={metric.actual}",
            )
        return

    lines = [f"# {case.id}"]
    if any(metric.actual == 0 for metric in metrics):
        lines.append("# Zero scan counter: review the workload before adopting.")
    lines.append("[queries.budgets]")
    for metric in metrics:
        if (proposal := metric.proposal) is not None:
            lines.append(
                f"{metric.metric} = {{ baseline = {proposal.baseline}, max = {proposal.max} }}"
            )
    yield "stdout", "\n".join(lines) + "\n"


def text(report: RunReport, manifest: Path) -> Iterator[TextLine]:
    for error in report.errors:
        if error.code == "manifest":
            yield "stderr", f"ERROR {manifest}: {error.text_detail}"
            if report.command == "check":
                return
        else:
            yield "stderr", f"ERROR {error.text_detail}"
    for case in report.cases:
        if case.error is not None:
            yield "stderr", f"ERROR {case.id}: {case.error.text_detail}"
        elif report.command == "measure":
            yield from _measure_text(case)
        else:
            for result in cast("tuple[Result, ...]", case.metrics):
                yield "stdout", line(case.id, result)
            for result in case.assertions:
                yield "stdout", assertion_line(case.id, result)
    totals = f"failed={report.failed} errors={report.error_count}"
    if report.command == "measure":
        if report.measured:
            yield (
                "stderr",
                (
                    "Review the individual budget snippets for their matching queries; "
                    "they are proposals, not a complete manifest or approved limits. "
                    "If adopting a proposal, merge it into or replace the query's "
                    "existing budget table rather than appending a duplicate table."
                ),
            )
        yield "stderr", f"Queries: measured={report.measured} {totals}"
    else:
        yield "stdout", f"Queries: passed={report.passed} {totals}"
