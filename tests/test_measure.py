import hashlib
import shutil
import subprocess
import sys
import tomllib

import pytest

from scan_budget import service
from scan_budget.config import load
from scan_budget.measure import Measurement, Proposal
from tests import EXAMPLES, MANIFEST


def invoke(command, path, *args):
    return subprocess.run(
        [sys.executable, "-m", "scan_budget", command, str(path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def digests(root):
    return {
        path.relative_to(root): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def copied_examples(tmp_path):
    return shutil.copytree(EXAMPLES, tmp_path / "examples with spaces")


def parse_snippet(snippet):
    return tomllib.loads(snippet)["queries"]["budgets"]


def test_budgetless_example_round_trips_without_writes(copied_examples):
    path = copied_examples / "measure.toml"
    before = digests(copied_examples)
    check = invoke("check", path)
    assert check.returncode == 2 and "budgets" in check.stderr
    measured = invoke("measure", path)
    assert measured.returncode == 0
    assert "individual" in measured.stderr.lower()
    assert "review" in measured.stderr.lower()
    assert measured.stderr.splitlines()[-1] == "Queries: measured=1 failed=0 errors=0"
    assert measured.stdout.startswith("# sorted\n")
    budgets = parse_snippet(measured.stdout)
    assert list(budgets) == ["bytes_read", "row_groups"]
    assert budgets == {
        "bytes_read": {"baseline": 32869, "max": 32869},
        "row_groups": {"baseline": 1, "max": 1},
    }
    assert digests(copied_examples) == before

    adopted = copied_examples / "adopted.toml"
    adopted.write_text(
        path.read_text(encoding="utf-8") + measured.stdout, encoding="utf-8"
    )
    before = digests(copied_examples)
    checked = invoke("check", adopted)
    assert checked.returncode == 0 and checked.stderr == ""
    assert "Queries: passed=1 failed=0 errors=0" in checked.stdout
    assert digests(copied_examples) == before


def test_measure_ignores_breached_maxima_and_keeps_manifest_order(copied_examples):
    path = copied_examples / MANIFEST.name
    before = digests(copied_examples)
    selected = ("--query", "shuffled", "--query", "sorted", "--query", "shuffled")
    assert invoke("check", path, *selected).returncode == 1
    measured = invoke("measure", path, *selected, "--headroom-percent", "1")
    assert measured.returncode == 0
    sorted_snippet, shuffled_snippet = measured.stdout.strip().split("\n\n")
    assert sorted_snippet.startswith("# sorted\n")
    assert shuffled_snippet.startswith("# shuffled\n")
    assert parse_snippet(sorted_snippet) == {
        "bytes_read": {"baseline": 32869, "max": 33198},
        "row_groups": {"baseline": 1, "max": 2},
    }
    assert parse_snippet(shuffled_snippet) == {
        "bytes_read": {"baseline": 246854, "max": 249323},
        "row_groups": {"baseline": 16, "max": 17},
    }
    assert "Queries: measured=2 failed=0 errors=0" in measured.stderr
    assert digests(copied_examples) == before

    prefix, sorted_case, shuffled_case = path.read_text(encoding="utf-8").split(
        "[[queries]]"
    )
    adopted = copied_examples / "adopted.toml"
    adopted.write_text(
        prefix
        + "".join(
            f"[[queries]]{case.split('[queries.budgets]', 1)[0]}{snippet}\n\n"
            for case, snippet in zip(
                (sorted_case, shuffled_case),
                (sorted_snippet, shuffled_snippet),
                strict=True,
            )
        ),
        encoding="utf-8",
    )
    checked = invoke("check", adopted)
    assert checked.returncode == 0 and checked.stderr == ""
    assert "Queries: passed=2 failed=0 errors=0" in checked.stdout


def test_zero_work_stays_zero_with_maximum_headroom(copied_examples):
    path = copied_examples / "measure.toml"
    sql = copied_examples / "queries/selective.sql"
    # An eliminated filter can read metadata with zero groups. Use the
    # constant SELECT control to demonstrate zero for both counters.
    sql.write_text("SELECT 1\n", encoding="utf-8")
    path.write_text(
        path.read_text(encoding="utf-8")
        .replace("expected_rows = 8", "expected_rows = 1")
        .replace("min_row_groups = 1", "min_row_groups = 0"),
        encoding="utf-8",
    )
    before = digests(copied_examples)
    measured = invoke("measure", path, "--headroom-percent", "100")
    assert measured.returncode == 0
    assert parse_snippet(measured.stdout) == {
        name: {"baseline": 0, "max": 0} for name in ("bytes_read", "row_groups")
    }
    assert "zero" in measured.stdout.lower() and "review" in measured.stdout.lower()
    assert digests(copied_examples) == before


@pytest.mark.parametrize("headroom", ["-1", "101", "1.5", "true", "1e2", "1_0", ""])
def test_invalid_headroom_is_usage_error_before_manifest_load(headroom, tmp_path):
    result = invoke(
        "measure", tmp_path / "missing.toml", f"--headroom-percent={headroom}"
    )
    assert result.returncode == 2 and result.stdout == ""
    assert "usage:" in result.stderr and "--headroom-percent" in result.stderr
    assert "missing.toml" not in result.stderr


def test_no_write_or_accept_flag():
    for flag in ("--write", "--accept"):
        result = invoke("measure", EXAMPLES / "measure.toml", flag)
        assert result.returncode == 2 and result.stdout == ""
        assert "unrecognized arguments: " + flag in result.stderr


def test_failed_assertions_keep_observations_without_writes(copied_examples):
    path = copied_examples / "measure.toml"
    (copied_examples / "queries/selective.sql").write_text(
        "SELECT 1\n", encoding="utf-8"
    )
    before = digests(copied_examples)
    measured = invoke("measure", path)
    assert measured.returncode == 1 and measured.stdout == ""
    assert (
        "FAIL sorted assertion expected_rows eq expected=8 actual=1" in measured.stderr
    )
    assert (
        "FAIL sorted assertion min_row_groups gte expected=1 actual=0"
        in measured.stderr
    )
    assert "sorted bytes_read (bytes) actual=0" in measured.stderr
    assert "sorted row_groups (groups) actual=0" in measured.stderr
    assert "Queries: measured=0 failed=1 errors=0" in measured.stderr
    assert digests(copied_examples) == before


def test_errors_win_without_losing_failed_and_measured_cases(copied_examples):
    path = copied_examples / MANIFEST.name
    text = path.read_text(encoding="utf-8")
    sorted_case = "[[queries]]" + text.split("[[queries]]")[1]
    failed = sorted_case.replace('id = "sorted"', 'id = "failed"').replace(
        "# Intentional negative control", "[queries.assertions]\nexpected_rows = 7\n"
    )
    path.write_text(text + "\n" + failed, encoding="utf-8")
    corrupt = copied_examples / "fixtures/shuffled.parquet"
    data = corrupt.read_bytes()
    corrupt.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    before = digests(copied_examples)
    measured = invoke(
        "measure",
        path,
        "--query",
        "missing-z",
        "--query",
        "shuffled",
        "--query",
        "failed",
        "--query",
        "sorted",
        "--query",
        "missing-a",
        "--query",
        "missing-z",
    )
    assert measured.returncode == 2
    assert measured.stdout.startswith("# sorted\n")
    assert parse_snippet(measured.stdout)["row_groups"] == {"baseline": 1, "max": 1}
    assert "ERROR shuffled: fixture sha256 mismatch" in measured.stderr
    assert "FAIL failed assertion expected_rows" in measured.stderr
    assert measured.stderr.splitlines()[:2] == [
        "ERROR unknown query id: 'missing-a'",
        "ERROR unknown query id: 'missing-z'",
    ]
    assert "Queries: measured=1 failed=1 errors=3" in measured.stderr
    assert digests(copied_examples) == before


@pytest.mark.parametrize("values", [{}, {"bytes_read": 0, "row_groups": True}])
def test_service_requests_both_counters_once_and_continues_on_bad_evidence(
    monkeypatch, values
):
    cases = load(MANIFEST)
    calls = []

    def runner(case, *, requested):
        calls.append((case.id, set(requested)))
        return [], values if case.id == "sorted" else {"bytes_read": 1, "row_groups": 1}

    monkeypatch.setattr(service, "run", runner)
    report = service.execute(cases, ["shuffled", "sorted", "sorted"], "measure")
    assert calls == [(case.id, {"bytes_read", "row_groups"}) for case in cases]
    assert report.exit_code == 2
    bad, measured = report.cases
    assert bad.error is not None and bad.error.code == "profile" and not bad.metrics
    assert measured.status == "measured" and measured.row_count == 0


def test_measure_model_preserves_failed_observation_without_proposal():
    cases = load(EXAMPLES / "measure.toml", mode="measure")

    def runner(case):
        return [1], {"bytes_read": 123, "row_groups": 1}

    report = service.execute(cases, None, "measure", runner=runner)
    assert (report.measured, report.failed, report.error_count, report.exit_code) == (
        0,
        1,
        0,
        1,
    )
    (failed,) = report.cases
    assert (failed.status, failed.row_count) == ("fail", 1)
    assert failed.metrics == (
        Measurement("bytes_read", 123, None),
        Measurement("row_groups", 1, None),
    )


def test_measure_assertion_uses_observation_not_existing_maximum(copied_examples):
    path = copied_examples / "measure.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text + "[queries.budgets]\nrow_groups = { baseline = 0, max = 0 }\n",
        encoding="utf-8",
    )
    assert invoke("check", path).returncode == 2
    measured = invoke("measure", path)
    assert measured.returncode == 0
    assert parse_snippet(measured.stdout)["row_groups"] == {"baseline": 1, "max": 1}
    assert (
        "PASS sorted assertion min_row_groups gte expected=1 actual=1"
        in measured.stderr
    )


@pytest.mark.parametrize("budget", ["", "row_groups = { baseline = 0, max = 0 }"])
def test_invalid_check_policy_cannot_reach_runner(tmp_path, budget):
    path = tmp_path / "measure.toml"
    original = (EXAMPLES / path.name).read_text(encoding="utf-8")
    path.write_text(
        original + (f"[queries.budgets]\n{budget}\n" if budget else ""),
        encoding="utf-8",
    )
    cases = load(path, mode="measure")

    def runner(case):
        pytest.fail(f"check must reject invalid policy before executing {case.id}")

    report = service.execute(cases, None, "check", runner=runner)
    assert report.exit_code == 2
    (case,) = report.cases
    assert (
        case.status == "error" and case.error is not None and case.error.code == "input"
    )


@pytest.mark.parametrize("headroom", [-1, 101, 1.5, True])
def test_service_rejects_invalid_headroom_before_execution(headroom):
    def runner(case):
        pytest.fail(f"invalid headroom must be rejected before executing {case.id}")

    with pytest.raises(ValueError, match="integer from 0 to 100"):
        service.execute(
            load(MANIFEST), None, "measure", runner=runner, headroom_percent=headroom
        )


def test_large_integers_keep_exact_precision():
    def runner(case):
        return [], {"bytes_read": 9007199254740993, "row_groups": 1}

    report = service.execute(
        load(MANIFEST), ["sorted"], "measure", runner=runner, headroom_percent=1
    )
    (case,) = report.cases
    assert case.metrics == (
        Measurement(
            "bytes_read", 9007199254740993, Proposal(9007199254740993, 9097271247288403)
        ),
        Measurement("row_groups", 1, Proposal(1, 2)),
    )
