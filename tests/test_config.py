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


def test_assertions_are_opt_in_and_accept_zero(tmp_path):
    path = tmp_path / MANIFEST.name
    text = MANIFEST.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "# Intentional negative control",
            "[queries.assertions]\nexpected_rows = 0\nmin_row_groups = 0\n\n"
            "# Intentional negative control",
        ),
        encoding="utf-8",
    )
    sorted_case, shuffled_case = load(path)
    assert (
        sorted_case.assertions.expected_rows,
        sorted_case.assertions.min_row_groups,
    ) == (0, 0)
    assert (
        shuffled_case.assertions.expected_rows,
        shuffled_case.assertions.min_row_groups,
    ) == (None, None)


@pytest.mark.parametrize(
    "block,error",
    [
        ("assertions = true\n", "expected a table"),
        ("[queries.assertions]\n", "expected at least one rule"),
        ("[queries.assertions]\nexpected_rows = true\n", "expected_rows.*integer"),
        ("[queries.assertions]\nexpected_rows = 8.0\n", "expected_rows.*integer"),
        ("[queries.assertions]\nexpected_rows = '8'\n", "expected_rows.*integer"),
        ("[queries.assertions]\nexpected_rows = -1\n", "expected_rows.*integer"),
        ("[queries.assertions]\nmin_row_groups = false\n", "min_row_groups.*integer"),
        ("[queries.assertions]\nmin_row_groups = 1.0\n", "min_row_groups.*integer"),
        ("[queries.assertions]\nmin_row_groups = -1\n", "min_row_groups.*integer"),
        ("[queries.assertions]\nunknown = 1\n", "unexpected fields.*unknown"),
        ("[queries.assertions]\nmin_row_groups = 3\n", "min_row_groups.*maximum"),
    ],
)
def test_invalid_assertions(tmp_path, block, error):
    path = tmp_path / MANIFEST.name
    text = MANIFEST.read_text(encoding="utf-8").split("# Intentional negative control")[
        0
    ]
    if block.startswith("["):
        text += block
    else:
        text = text.replace("[queries.budgets]", block + "[queries.budgets]")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        load(path)


def test_minimum_can_equal_maximum(tmp_path):
    path = tmp_path / MANIFEST.name
    text = MANIFEST.read_text(encoding="utf-8").split("# Intentional negative control")[
        0
    ]
    path.write_text(
        text + "[queries.assertions]\nmin_row_groups = 2\n", encoding="utf-8"
    )
    (case,) = load(path)
    assert case.assertions.min_row_groups == case.budgets["row_groups"]["max"] == 2


def test_only_measure_accepts_omitted_budgets():
    path = EXAMPLES / "measure.toml"
    (case,) = load(path, mode="measure")
    assert case.budgets == {} and case.assertions.min_row_groups == 1
    for options in ({}, {"mode": "check"}):
        with pytest.raises(ValueError, match="budgets"):
            load(path, **options)


@pytest.mark.parametrize(
    "budget,error",
    [
        ("budgets = {}", "expected at least one metric"),
        ("budgets = true", "expected at least one metric"),
        ("budgets = { rows = { baseline = 1, max = 2 } }", "unknown metric rows"),
        ("budgets = { row_groups = { baseline = 1 } }", "unexpected fields.*max"),
        ("budgets = { row_groups = { baseline = 1, max = true } }", "max.*integer"),
    ],
)
def test_measure_rejects_malformed_supplied_budgets(tmp_path, budget, error):
    path = tmp_path / "measure.toml"
    text = (EXAMPLES / path.name).read_text(encoding="utf-8")
    path.write_text(
        text.replace("[queries.assertions]", f"{budget}\n[queries.assertions]"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=error):
        load(path, mode="measure")


@pytest.mark.parametrize("key", ["duckdb_version", "relation", "sha256"])
def test_measure_still_requires_version_relation_and_digest(tmp_path, key):
    path = tmp_path / "measure.toml"
    text = (EXAMPLES / path.name).read_text(encoding="utf-8")
    path.write_text(
        "\n".join(line for line in text.splitlines() if not line.startswith(key)),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=f"missing or unexpected fields.*{key}"):
        load(path, mode="measure")
