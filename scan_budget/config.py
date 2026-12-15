import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .metrics import COUNTERS


@dataclass(frozen=True)
class Case:
    id: str
    sql: Path
    fixture: Path
    sha256: str
    relation: str
    budgets: dict[str, dict[str, int]]


def fields(table, expected, label):
    if not isinstance(table, dict):
        raise ValueError(f"{label}: expected a table")  # noqa: TRY004 - invalid manifest content
    difference = table.keys() ^ expected
    if difference:
        raise ValueError(f"{label}: missing or unexpected fields: {sorted(difference)}")


def local_path(root, name, value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or Path(value).anchor
        or any(c in value for c in ":*?[]\0")
        or value.startswith("\\")
    ):
        raise ValueError(f"{name}: expected a relative local file path without globs")
    path = (root / value).resolve()
    if any(c in str(path) for c in "*?[]"):
        raise ValueError(f"{name}: glob characters in resolved path")
    return path


def parse_case(root, item, label):
    fields(item, {"id", "sql", "fixture", "sha256", "relation", "budgets"}, label)
    for key, pattern in [
        ("id", r"[\w][\w.-]*"),
        ("relation", r"[A-Za-z_]\w*"),
        ("sha256", r"[0-9a-fA-F]{64}"),
    ]:
        if not isinstance(item[key], str) or not re.fullmatch(
            pattern, item[key], re.ASCII
        ):
            raise ValueError(f"{label}.{key}: invalid value")
    budgets = item["budgets"]
    if not isinstance(budgets, dict) or not budgets:
        raise ValueError(f"{label}.budgets: expected at least one metric")
    for metric, limits in budgets.items():
        if metric not in COUNTERS:
            raise ValueError(f"{label}.budgets: unknown metric {metric}")
        fields(limits, {"baseline", "max"}, f"{label}.{metric}")
        for key, value in limits.items():
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"{label}.{metric}.{key}: expected a nonnegative integer"
                )
    return Case(
        item["id"],
        local_path(root, f"{label}.sql", item["sql"]),
        local_path(root, f"{label}.fixture", item["fixture"]),
        item["sha256"].lower(),
        item["relation"],
        budgets,
    )


def load(path: Path) -> list[Case]:
    with path.open("rb") as f:
        doc = tomllib.load(f)
    fields(doc, {"duckdb_version", "queries"}, "manifest")
    if doc["duckdb_version"] != duckdb.__version__ or duckdb.__version__ != "2.0.1":
        raise ValueError(
            f"duckdb_version: require 2.0.1, installed {duckdb.__version__}, manifest {doc['duckdb_version']!r}"
        )
    if not isinstance(doc["queries"], list) or not doc["queries"]:
        raise ValueError("queries: expected a nonempty array of tables")
    cases = {}
    for index, item in enumerate(doc["queries"]):
        case = parse_case(path.resolve().parent, item, f"queries[{index}]")
        if case.id in cases:
            raise ValueError(f"duplicate query id: {case.id}")
        cases[case.id] = case
    return list(cases.values())


def verify(case: Case) -> str:
    # Validate each selected input just before binding it, not at process startup.
    try:
        with case.fixture.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
    except OSError as exc:
        raise ValueError(f"fixture: {exc}") from exc
    if digest != case.sha256:
        raise ValueError(
            f"fixture sha256 mismatch: expected {case.sha256}, got {digest}"
        )
    try:
        sql = case.sql.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"sql: {exc}") from exc
    if not sql:
        raise ValueError("sql: empty query")
    return sql
