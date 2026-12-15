from .budget import Result

UNITS = {"row_groups": "groups", "bytes_read": "bytes"}


def line(query_id: str, result: Result) -> str:
    verdict = "PASS" if result.passed else "FAIL"
    return (
        f"{verdict} {query_id} {result.metric} ({UNITS[result.metric]}) "
        f"baseline={result.baseline} actual={result.actual} "
        f"delta={result.delta:+d} limit={result.limit}"
    )
