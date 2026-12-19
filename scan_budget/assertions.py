from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Assertions:
    expected_rows: int | None = None
    min_row_groups: int | None = None


@dataclass(frozen=True)
class AssertionResult:
    name: str
    operator: Literal["eq", "gte"]
    expected: int
    actual: int
    passed: bool


def evaluate(
    rules: Assertions, row_count: int, values: dict[str, int]
) -> tuple[AssertionResult, ...]:
    """Check cardinality and query-wide work, not result equality or file identity."""
    results = []
    if (expected := rules.expected_rows) is not None:
        results.append(
            AssertionResult(
                "expected_rows", "eq", expected, row_count, row_count == expected
            )
        )
    if (minimum := rules.min_row_groups) is not None:
        groups = values.get("row_groups")
        if type(groups) is not int or groups < 0:
            raise ValueError("row_groups: measurement unavailable")
        results.append(
            AssertionResult("min_row_groups", "gte", minimum, groups, groups >= minimum)
        )
    return tuple(results)
