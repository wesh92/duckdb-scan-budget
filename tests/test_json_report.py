import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tests import EXAMPLES, MANIFEST

ROOT = Path(__file__).resolve().parents[1]
GOLDENS = ROOT / "tests/fixtures/reports"
PATH_SENTINEL = "private-path-é-雪"
SQL_SENTINEL = "private_sql_marker"


@pytest.fixture(scope="module")
def validator():
    schema = json.loads((ROOT / "docs/report-v1.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def invoke(command, manifest, *args, missing_counter=False, encoding="ascii"):
    python_args = ["-m", "scan_budget"]
    if missing_counter:
        # Remove only the counter at the extraction boundary in the child. SQL,
        # DuckDB's real profile, metric validation, service and CLI still run.
        python_args = [
            "-c",
            """
from scan_budget import runner
from scan_budget.cli import main

extract = runner.extract

def without_counter(profile, requested):
    del profile['query']['total_row_groups_scanned']
    return extract(profile, requested)

runner.extract = without_counter
raise SystemExit(main())
""",
        ]
    return subprocess.run(
        [sys.executable, *python_args, command, str(manifest), *args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        env={
            **os.environ,
            "PYTHONIOENCODING": encoding,
            "PYTHONINTMAXSTRDIGITS": "4300",
        },
    )


def json_output(command, manifest, *args, **kwargs):
    return invoke(command, manifest, "--format", "json", *args, **kwargs)


def assert_report(validator, result, name, exit_code):
    assert result.returncode == exit_code
    assert result.stderr == b""
    output = result.stdout.decode("utf-8")
    assert output.endswith("\n") and output.count("\n") == 1 and "\r" not in output
    assert "\x1b" not in output
    assert SQL_SENTINEL not in output and "private-path" not in output
    report = json.loads(output)
    validator.validate(report)
    assert report["exit_code"] == result.returncode
    assert report == json.loads((GOLDENS / f"{name}.json").read_bytes())
    return report


@pytest.mark.parametrize(
    "command,example,args,golden,code",
    [
        ("check", MANIFEST.name, ("--query", "sorted"), "check-pass", 0),
        ("check", MANIFEST.name, (), "check-fail", 1),
        ("measure", "measure.toml", ("--headroom-percent", "1"), "measure-pass", 0),
    ],
)
def test_examples(validator, command, example, args, golden, code):
    path = EXAMPLES / example
    result = json_output(command, path, *args)
    assert_report(validator, result, golden, code)
    assert result.stdout == json_output(command, path, *args).stdout


@pytest.fixture
def local_examples(tmp_path):
    return shutil.copytree(EXAMPLES, tmp_path / PATH_SENTINEL)


def test_one_metric_only(validator, local_examples):
    path = local_examples / MANIFEST.name
    path.write_text(
        MANIFEST.read_text(encoding="utf-8").replace(
            "bytes_read = { baseline = 32869, max = 40000 }\n", ""
        ),
        encoding="utf-8",
    )
    result = json_output("check", path, "--query", "sorted")
    assert_report(validator, result, "check-groups-only", 0)


def test_mixed_check_keeps_verdicts_and_counts_errors_once(validator, local_examples):
    path = local_examples / MANIFEST.name
    prefix, sorted_case, shuffled_case = path.read_text(encoding="utf-8").split(
        "[[queries]]"
    )
    broken_case = sorted_case.replace('id = "sorted"', 'id = "bad-hash"').replace(
        'sha256 = "90', 'sha256 = "00'
    )
    path.write_text(
        f"{prefix}[[queries]]{broken_case}[[queries]]{sorted_case}[[queries]]{shuffled_case}",
        encoding="utf-8",
    )
    result = json_output(
        "check",
        path,
        "--query",
        "shuffled",
        "--query",
        "bad-hash",
        "--query",
        "sorted",
        "--query",
        PATH_SENTINEL,
        "--query",
        PATH_SENTINEL,
        "--query",
        "unknown",
        "--query",
        "sorted",
    )
    assert_report(validator, result, "check-mixed", 2)


def test_negative_delta_and_numeric_zero(validator, local_examples):
    path = local_examples / MANIFEST.name
    (local_examples / "queries/selective.sql").write_text(
        f"SELECT 1 /* {SQL_SENTINEL} */\n", encoding="utf-8"
    )
    result = json_output("check", path, "--query", "sorted")
    assert_report(validator, result, "check-zero", 0)


def test_measure_assertion_failure_withholds_proposals(validator, local_examples):
    path = local_examples / "measure.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "expected_rows = 8", "expected_rows = 7"
        ),
        encoding="utf-8",
    )
    assert_report(validator, json_output("measure", path), "measure-fail", 1)


def test_mixed_measure_keeps_verdicts_and_hides_engine_text(validator, local_examples):
    path = local_examples / "measure.toml"
    prefix, sorted_case = path.read_text(encoding="utf-8").split("[[queries]]")
    broken = sorted_case.replace('id = "sorted"', 'id = "broken"').replace(
        "queries/selective.sql", "queries/broken.sql"
    )
    wrong_rows = sorted_case.replace('id = "sorted"', 'id = "wrong-rows"').replace(
        "expected_rows = 8", "expected_rows = 7"
    )
    (local_examples / "queries/broken.sql").write_text(
        f"SELECT * FROM {SQL_SENTINEL}\n", encoding="utf-8"
    )
    path.write_text(
        "[[queries]]".join([prefix, broken + "\n", wrong_rows + "\n", sorted_case]),
        encoding="utf-8",
    )
    text = invoke("measure", path)
    assert text.returncode == 2 and SQL_SENTINEL.encode() in text.stderr
    assert_report(validator, json_output("measure", path), "measure-mixed", 2)


@pytest.mark.parametrize("command", ["check", "measure"])
@pytest.mark.parametrize(
    "document",
    ["[[queries]\n", "queries=" + "[" * 2000 + "0" + "]" * 2000],
    ids=["syntax", "nested"],
)
def test_malformed_toml(validator, local_examples, command, document):
    path = local_examples / "broken.toml"
    path.write_text(document, encoding="utf-8")
    result = json_output(command, path, "--query", "also-unknown", encoding="utf-16-le")
    assert_report(validator, result, f"{command}-manifest-error", 2)


@pytest.mark.parametrize(
    "command,example,field",
    [
        ("check", MANIFEST.name, "baseline = 32869"),
        ("check", MANIFEST.name, "max = 40000"),
        ("measure", "measure.toml", "expected_rows = 8"),
    ],
)
def test_unrepresentable_decimal_is_safe_manifest_error(
    validator, local_examples, command, example, field
):
    path = local_examples / example
    # tomllib accepts long hexadecimal integers even when Python's decimal
    # digit guard prevents representing the same value in a JSON number.
    replacement = f"{field.split(' = ')[0]} = 0x{'f' * 4000}"
    path.write_text(
        path.read_text(encoding="utf-8").replace(field, replacement, 1),
        encoding="utf-8",
    )
    result = json_output(command, path)
    assert_report(validator, result, f"{command}-manifest-error", 2)


@pytest.mark.parametrize("command", ["check", "measure"])
def test_missing_counter(validator, command):
    result = json_output(command, MANIFEST, "--query", "sorted", missing_counter=True)
    assert_report(validator, result, f"{command}-profile-error", 2)


@pytest.mark.parametrize(
    "command,example", [("check", MANIFEST.name), ("measure", "measure.toml")]
)
def test_explicit_text_is_legacy_default(command, example):
    path = EXAMPLES / example
    default = invoke(command, path)
    explicit = invoke(command, path, "--format", "text")
    assert (explicit.returncode, explicit.stdout, explicit.stderr) == (
        default.returncode,
        default.stdout,
        default.stderr,
    )
    assert b"Queries:" in default.stdout + default.stderr


@pytest.mark.parametrize(
    "command,args",
    [
        ("check", ("--format", "ndjson")),
        ("measure", ("--format", "ndjson")),
        ("measure", ("--format", "json", "--headroom-percent", "101")),
    ],
)
def test_usage_errors_are_not_json(command, args):
    result = invoke(command, MANIFEST, *args)
    assert result.returncode == 2 and result.stdout == b""
    assert b"usage:" in result.stderr


def test_schema_allows_additive_fields(validator):
    report = json.loads((GOLDENS / "check-pass.json").read_bytes())
    report["extension"] = True
    report["summary"]["extension"] = [None]
    report["cases"][0]["metrics"][0]["extension"] = {"anything": 0}
    validator.validate(report)


@pytest.mark.parametrize(
    "name,path,value",
    [
        ("check-pass", ("schema_version",), 2),
        ("check-pass", ("cases", 0, "status"), "measured"),
        ("check-pass", ("cases", 0, "row_count"), -1),
        ("check-pass", ("cases", 0, "metrics", 0, "unit"), "groups"),
        ("check-pass", ("cases", 0, "metrics", 0, "actual"), True),
        ("check-pass", ("cases", 0, "metrics", 0, "actual"), 0.5),
        ("measure-pass", ("cases", 0, "assertions", 0, "expected"), True),
        ("measure-pass", ("cases", 0, "assertions", 0, "operator"), "gte"),
        ("measure-pass", ("cases", 0, "metrics", 0, "proposal"), None),
        (
            "measure-fail",
            ("cases", 0, "metrics", 0, "proposal"),
            {"baseline": 0, "max": 0},
        ),
        ("check-manifest-error", ("errors", 0, "code"), "input"),
        ("check-profile-error", ("cases", 0, "row_count"), 0),
        ("check-profile-error", ("cases", 0, "error"), None),
    ],
)
def test_schema_rejects_wrong_variants(validator, name, path, value):
    report = json.loads((GOLDENS / f"{name}.json").read_bytes())
    target = report
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert not validator.is_valid(report)
