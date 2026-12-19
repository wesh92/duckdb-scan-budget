import tempfile
from dataclasses import replace

import duckdb
import pytest

from scan_budget.config import load
from scan_budget.runner import read_profile, run
from tests import MANIFEST


def test_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    sorted_case, shuffled_case = load(MANIFEST)
    expected_rows = [(i, i * 3) for i in range(9000, 9008)]
    expected_counters = {
        "sorted": {"row_groups": 1, "bytes_read": 32869},
        "shuffled": {"row_groups": 16, "bytes_read": 246854},
    }
    for cases in (
        (sorted_case, shuffled_case),
        (shuffled_case, sorted_case),
        (sorted_case, shuffled_case),
    ):
        for case in cases:
            rows, values = run(case)
            print(f"Pinned {case.id}: rows={rows} counters={values}")
            assert rows == expected_rows
            assert values == expected_counters[case.id]
            assert not list(tmp_path.iterdir())
    sql = tmp_path / "bad.sql"
    for text in [
        "SELECT missing FROM events",
        "SELECT 1; SELECT 2",
        "DROP VIEW events",
    ]:
        sql.write_text(text)
        with pytest.raises((ValueError, duckdb.Error)):
            run(replace(sorted_case, sql=sql))
        assert list(tmp_path.iterdir()) == [sql]


def test_missing_or_stale(tmp_path):
    path = tmp_path / "profile.json"
    with pytest.raises(ValueError, match="profile"):
        read_profile(path, "SELECT 1")
    path.write_text('{"query":{"sql":"SELECT 2"}}')
    with pytest.raises(ValueError, match="profile"):
        read_profile(path, "SELECT 1")


def test_requested_counters_for_bytes_only_case():
    sorted_case, _ = load(MANIFEST)
    case = replace(
        sorted_case, budgets={"bytes_read": sorted_case.budgets["bytes_read"]}
    )
    default_rows, default_values = run(case)
    rows, values = run(case, requested={"bytes_read", "row_groups"})
    assert rows == default_rows
    assert default_values == {"bytes_read": 32869}
    assert values == {"bytes_read": 32869, "row_groups": 1}
