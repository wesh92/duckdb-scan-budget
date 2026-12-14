import shutil

import pytest

from scan_budget.config import load, verify
from tests import EXAMPLES, MANIFEST


def test_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for case in load(MANIFEST):
        assert verify(case).startswith("SELECT")
        assert case.fixture.parent == EXAMPLES / "fixtures"


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("2.0.1", "2.0.2", "duckdb_version"),
        ('"shuffled"', '"sorted"', "id"),
        ("row_groups", "rows", "rows"),
        ("max = 2", "max = true", "max"),
        ("baseline = 1", "baseline = -1", "baseline"),
        ('"events"', '"bad id"', "relation"),
        ("fixtures/sorted.parquet", "https://site/test", "fixture"),
        ("queries/selective.sql", "gone", "sql"),
        ("fixtures/sorted.parquet", "gone", "fixture"),
        ("90ce", "invalid", "sha256"),
    ],
)
def test_invalid(tmp_path, old, new, error):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    path = tmp_path / MANIFEST.name
    text = MANIFEST.read_text().replace(old, new, 1)

    path.write_text(text)
    with pytest.raises(ValueError, match=error):
        for case in load(path):
            verify(case)


def test_empty_budgets(tmp_path):
    path = tmp_path / MANIFEST.name
    path.write_text(MANIFEST.read_text().split("row_groups", 1)[0])
    with pytest.raises(ValueError, match="budgets"):
        load(path)


def test_tamper(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    case = load(tmp_path / MANIFEST.name)[0]
    data = bytearray(case.fixture.read_bytes())
    data[0] ^= 1
    case.fixture.write_bytes(data)
    with pytest.raises(ValueError, match="sha256"):
        verify(case)
