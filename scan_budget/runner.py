import json
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .config import Case, verify
from .metrics import extract


def read_profile(path: Path, sql: str) -> dict:
    try:
        profile = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read DuckDB profile: {exc}") from exc
    query = profile.get("query") if isinstance(profile, dict) else None
    if not isinstance(query, dict) or query.get("sql") != sql:
        raise ValueError("profile does not match the executed SQL")
    return profile


def run(case: Case, *, requested: Iterable[str] | None = None):
    sql = verify(case)
    with TemporaryDirectory(prefix="scan-budget-") as folder:
        path = Path(folder) / "profile.json"
        with duckdb.connect(":memory:", config={"threads": 1}) as db:
            statements = db.extract_statements(sql)
            if (
                len(statements) != 1
                or statements[0].type != duckdb.StatementType.SELECT
            ):
                raise ValueError("sql: expected exactly one SELECT")
            db.read_parquet(str(case.fixture)).create_view(case.relation)
            db.execute("SET enable_profiling = 'json'")
            db.execute("SET profiling_output = ?", [str(path)])
            rows = db.execute(sql).fetchall()
            profile = read_profile(path, sql)
            return rows, extract(
                profile, case.budgets if requested is None else sorted(requested)
            )
