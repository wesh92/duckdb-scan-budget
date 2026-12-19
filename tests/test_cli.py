import shutil
import subprocess
import sys

import pytest

from tests import EXAMPLES, MANIFEST

SORTED = (
    "PASS sorted bytes_read (bytes) baseline=32869 actual=32869 delta=+0 limit=40000\n"
    "PASS sorted row_groups (groups) baseline=1 actual=1 delta=+0 limit=2\n"
)
SHUFFLED = (
    "FAIL shuffled bytes_read (bytes) baseline=32869 actual=246854 delta=+213985 limit=40000\n"
    "FAIL shuffled row_groups (groups) baseline=1 actual=16 delta=+15 limit=2\n"
)


def check(*args, path=MANIFEST):
    return subprocess.run(
        [sys.executable, "-m", "scan_budget", "check", str(path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def outcome(result):
    return result.stdout, result.stderr, result.returncode


def test_examples():
    before = {p: p.read_bytes() for p in EXAMPLES.rglob("*") if p.is_file()}
    assert outcome(check("--query", "sorted")) == (
        SORTED + "Queries: passed=1 failed=0 errors=0\n",
        "",
        0,
    )
    assert outcome(check("--query", "shuffled")) == (
        SHUFFLED + "Queries: passed=0 failed=1 errors=0\n",
        "",
        1,
    )
    both = (SORTED + SHUFFLED + "Queries: passed=1 failed=1 errors=0\n", "", 1)
    assert outcome(check()) == both
    assert (
        outcome(
            check("--query", "shuffled", "--query", "sorted", "--query", "shuffled")
        )
        == both
    )
    assert before == {p: p.read_bytes() for p in EXAMPLES.rglob("*") if p.is_file()}


def test_bad_manifest(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text("unexpected = 1\n", encoding="utf-8")
    assert outcome(check("--query", "missing", path=path)) == (
        "",
        (
            f"ERROR {path}: manifest: missing or unexpected fields: "
            "['duckdb_version', 'queries', 'unexpected']\n"
        ),
        2,
    )


def test_unknown_and_known():
    assert outcome(
        check(
            "--query",
            "missing-z",
            "--query",
            "shuffled",
            "--query",
            "missing-a",
            "--query",
            "missing-z",
        )
    ) == (
        SHUFFLED + "Queries: passed=0 failed=1 errors=2\n",
        "ERROR unknown query id: 'missing-a'\nERROR unknown query id: 'missing-z'\n",
        2,
    )


def test_query_error_then_pass(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    path = tmp_path / MANIFEST.name
    # Prepend a copy of the sorted case with an invalid statement; the original
    # sorted query must still run after the error.
    manifest = path.read_text(encoding="utf-8")
    prelude, sorted_case = manifest.split("[[queries]]", 2)[:2]
    broken_case = sorted_case.replace('id = "sorted"', 'id = "broken"').replace(
        "queries/selective.sql", "queries/nonselect.sql"
    )
    path.write_text(
        prelude + "[[queries]]" + broken_case + "[[queries]]" + sorted_case,
        encoding="utf-8",
    )
    (tmp_path / "queries/nonselect.sql").write_text(
        "CREATE TABLE denied (i INT)\n", encoding="utf-8"
    )
    assert outcome(check(path=path)) == (
        SORTED + "Queries: passed=1 failed=0 errors=1\n",
        "ERROR broken: sql: expected exactly one SELECT\n",
        2,
    )


def test_precedence(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    path = tmp_path / MANIFEST.name
    path.write_text(path.read_text().replace("90ce", "00ce", 1))
    for args in [(), ("--query", "sorted")]:
        result = check(*args, path=path)
        assert result.returncode == 2 and "sha256" in result.stderr
        assert ("FAIL shuffled" in result.stdout) == (not args)
    assert check("--query", "").returncode == 2
    assert check("--query", "absent").returncode == 2


@pytest.fixture
def sorted_manifest(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    path = tmp_path / MANIFEST.name
    text = MANIFEST.read_text(encoding="utf-8").split("# Intentional negative control")[
        0
    ]
    path.write_text(text, encoding="utf-8")
    return path


def test_assertions_reject_zero_work_that_legacy_maxima_accept(sorted_manifest):
    (sorted_manifest.parent / "queries/selective.sql").write_text(
        "SELECT 1\n", encoding="utf-8"
    )
    assert outcome(check(path=sorted_manifest)) == (
        (
            "PASS sorted bytes_read (bytes) baseline=32869 actual=0 delta=-32869 limit=40000\n"
            "PASS sorted row_groups (groups) baseline=1 actual=0 delta=-1 limit=2\n"
            "Queries: passed=1 failed=0 errors=0\n"
        ),
        "",
        0,
    )
    sorted_manifest.write_text(
        sorted_manifest.read_text(encoding="utf-8")
        + "[queries.assertions]\nexpected_rows = 8\nmin_row_groups = 1\n",
        encoding="utf-8",
    )
    assert outcome(check(path=sorted_manifest)) == (
        (
            "PASS sorted bytes_read (bytes) baseline=32869 actual=0 delta=-32869 limit=40000\n"
            "PASS sorted row_groups (groups) baseline=1 actual=0 delta=-1 limit=2\n"
            "FAIL sorted assertion expected_rows eq expected=8 actual=1\n"
            "FAIL sorted assertion min_row_groups gte expected=1 actual=0\n"
            "Queries: passed=0 failed=1 errors=0\n"
        ),
        "",
        1,
    )


@pytest.mark.parametrize(
    "sql,expected_rows,minimum,bytes_only,actual_rows,actual_groups,exit_code",
    [
        (None, 8, 1, False, 8, 1, 0),
        (None, 7, 1, False, 8, 1, 1),
        ("SELECT * FROM events WHERE FALSE", 0, 0, False, 0, 0, 0),
        (None, 8, 1, True, 8, 1, 0),
        ("SELECT 1", 1, 1, True, 1, 0, 1),
    ],
)
def test_assertion_verdicts(
    sorted_manifest,
    sql,
    expected_rows,
    minimum,
    bytes_only,
    actual_rows,
    actual_groups,
    exit_code,
):
    if sql is not None:
        (sorted_manifest.parent / "queries/selective.sql").write_text(
            sql, encoding="utf-8"
        )
    text = sorted_manifest.read_text(encoding="utf-8")
    if bytes_only:
        text = text.replace("row_groups = { baseline = 1, max = 2 }\n", "")
    sorted_manifest.write_text(
        text
        + f"[queries.assertions]\nmin_row_groups = {minimum}\nexpected_rows = {expected_rows}\n",
        encoding="utf-8",
    )

    result = check(path=sorted_manifest)
    assert (result.returncode, result.stderr) == (exit_code, "")
    row_verdict = "PASS" if actual_rows == expected_rows else "FAIL"
    group_verdict = "PASS" if actual_groups >= minimum else "FAIL"
    assert result.stdout.splitlines()[-3:] == [
        f"{row_verdict} sorted assertion expected_rows eq expected={expected_rows} actual={actual_rows}",
        f"{group_verdict} sorted assertion min_row_groups gte expected={minimum} actual={actual_groups}",
        f"Queries: passed={1 - exit_code} failed={exit_code} errors=0",
    ]
    assert ("row_groups (groups)" in result.stdout) is not bytes_only
