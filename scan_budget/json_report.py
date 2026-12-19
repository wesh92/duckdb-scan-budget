"""Render the public report contract without exposing text-only diagnostics."""

import json

import duckdb

from .budget import Result
from .measure import Measurement
from .report import UNITS
from .service import CaseReport, Diagnostic, RunReport

SCHEMA_VERSION = 1


def _diagnostic(diagnostic: Diagnostic) -> dict:
    return {"code": diagnostic.code, "message": diagnostic.message}


def _metric(metric: Result | Measurement) -> dict:
    common = {
        "name": metric.metric,
        "unit": UNITS[metric.metric],
        "actual": metric.actual,
    }
    if isinstance(metric, Measurement):
        proposal = metric.proposal
        return {
            **common,
            "proposal": None
            if proposal is None
            else {"baseline": proposal.baseline, "max": proposal.max},
        }
    return {
        **common,
        "baseline": metric.baseline,
        "delta": metric.delta,
        "limit": metric.limit,
        "passed": metric.passed,
    }


def _case(case: CaseReport) -> dict:
    return {
        "id": case.id,
        "status": case.status,
        "row_count": case.row_count,
        "metrics": [_metric(metric) for metric in case.metrics],
        "assertions": [
            {
                "name": rule.name,
                "operator": rule.operator,
                "expected": rule.expected,
                "actual": rule.actual,
                "passed": rule.passed,
            }
            for rule in case.assertions
        ],
        "error": _diagnostic(case.error) if case.error is not None else None,
    }


def render(report: RunReport) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": report.command,
        "duckdb_version": duckdb.__version__,
        "exit_code": report.exit_code,
        "summary": {
            "passed": report.passed,
            "measured": report.measured,
            "failed": report.failed,
            "errors": report.error_count,
        },
        "errors": [_diagnostic(error) for error in report.errors],
        "cases": [_case(case) for case in report.cases],
    }
    return (
        json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    )
