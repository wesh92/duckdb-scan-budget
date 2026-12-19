"""Build and qualify the wheel without importing from the checkout."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from contextlib import contextmanager
from email.parser import BytesParser
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build_wheel(output, env):
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(output)],
        cwd=ROOT,
        env=env,
        check=True,
    )
    (wheel,) = output.glob("*.whl")
    with ZipFile(wheel) as archive:
        metadata_dir = "-".join(wheel.name.split("-", 2)[:2]) + ".dist-info"
        names = set(archive.namelist())
        modules = {
            f"scan_budget/{path.name}" for path in (ROOT / "scan_budget").glob("*.py")
        }
        metadata_files = {
            "METADATA",
            "WHEEL",
            "entry_points.txt",
            "licenses/LICENSE",
            "RECORD",
        }
        expected = modules | {f"{metadata_dir}/{name}" for name in metadata_files}
        if names != expected:
            raise RuntimeError(
                f"Unexpected wheel contents: missing {sorted(expected - names)}, "
                f"extra {sorted(names - expected)}"
            )
        metadata = BytesParser().parsebytes(archive.read(f"{metadata_dir}/METADATA"))
        if (
            metadata.get_all("Requires-Dist") != ["duckdb==2.0.1"]
            or "Private :: Do Not Upload" not in metadata.get_all("Classifier", [])
            or archive.read(f"{metadata_dir}/licenses/LICENSE").splitlines()
            != (ROOT / "LICENSE").read_bytes().splitlines()
        ):
            raise RuntimeError(
                "Wheel changed its runtime requirements, classifier, or license"
            )
    print(
        f"Wheel: {wheel.name} ({len(modules)} modules, license, DuckDB-only dependency)",
        flush=True,
    )
    return wheel


def install_wheel(wheel, venv, consumer, env):
    run = partial(subprocess.run, cwd=consumer, env=env, check=True)
    run(["uv", "venv", "--python", sys.executable, str(venv)])
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
    console = str(scripts / ("scan-budget.exe" if os.name == "nt" else "scan-budget"))
    run(["uv", "pip", "install", "--python", python, str(wheel)])
    probe = subprocess.check_output(
        [
            python,
            "-c",
            (
                "import json, sys, scan_budget; from importlib.metadata import distributions; "
                "print(json.dumps([sys.version_info[:2], scan_budget.__file__, "
                "{d.metadata['Name']: d.version for d in distributions()}]))"
            ),
        ],
        cwd=consumer,
        env=env,
    )
    version, module, installed = json.loads(probe)
    if (
        version != [3, 13]
        or not Path(module).resolve().is_relative_to(venv.resolve())
        or set(installed) != {"duckdb-scan-budget", "duckdb"}
        or installed["duckdb"] != "2.0.1"
    ):
        raise RuntimeError(f"Not a clean wheel install: {probe!r}")
    print(f"Installed in clean Python 3.13 environment: {installed}", flush=True)
    return python, console


def expect_exit(label, argv, expected, consumer, env):
    result = subprocess.run(
        argv, cwd=consumer, env=env, check=False, capture_output=True, timeout=60
    )
    print(f"{label}: exit {result.returncode} (expected {expected})", flush=True)
    if result.returncode != expected:
        raise RuntimeError(
            f"{label}: stdout={result.stdout!r}; stderr={result.stderr!r}"
        )
    return result.stdout, result.stderr


@contextmanager
def wheel_consumer():
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(key, None)
    with TemporaryDirectory(prefix="scan-budget-wheel-") as tmp:
        base = Path(tmp).resolve()
        if base.is_relative_to(ROOT):
            raise RuntimeError(
                "Wheel smoke requires a temporary directory outside the checkout"
            )
        wheel = build_wheel(base / "dist", env)
        consumer = base / "clean consumer"
        consumer.mkdir()
        print(
            "Consumer starts empty, outside the checkout, with no PYTHONPATH",
            flush=True,
        )
        python, console = install_wheel(wheel, base / "venv", consumer, env)
        yield wheel, consumer, python, console, env


def adoption_report(run, command, status):
    output, stderr = run(
        f"Adoption {command} JSON", command, status, "--format", "json"
    )
    if (
        stderr
        or not output.endswith(b"\n")
        or output.count(b"\n") != 1
        or b"\r" in output
    ):
        raise RuntimeError("Expected one LF-terminated JSON document and empty stderr")
    text = output.decode("utf-8")
    report = json.loads(text)
    if (report["schema_version"], report["command"], report["exit_code"]) != (
        1,
        command,
        status,
    ):
        raise RuntimeError(f"Unexpected adoption report: {report}")
    print(text, end="", flush=True)
    return report


def run_adoption(consumer, python, console, env):
    """Exercise the guide's actual snippets with a wheel, not checkout imports."""
    guide = (ROOT / "docs/adoption.md").read_text(encoding="utf-8")
    blocks = dict(
        re.findall(
            r"<!-- adoption: ([-\w]+) -->\n```\w+\n(.*?)^```$",
            guide,
            re.MULTILINE | re.DOTALL,
        )
    )
    fixture = consumer / "data/events.parquet"
    sql = consumer / "sql/events.sql"
    for path in (fixture, sql):
        path.parent.mkdir()
    shutil.copyfile(ROOT / "examples/fixtures/sorted.parquet", fixture)
    sql.write_text(blocks["direct"], encoding="utf-8")
    (consumer / "hash_fixture.py").write_text(blocks["digest"], encoding="utf-8")
    digest, _ = expect_exit(
        "Adoption hash_fixture.py", [python, "hash_fixture.py"], 0, consumer, env
    )
    initial = blocks["manifest"].replace("REPLACE_WITH_SHA256", digest.decode().strip())
    manifest = consumer / "scan-budget.toml"
    manifest.write_text(initial, encoding="utf-8")

    def run(label, command, status, *options):
        return expect_exit(
            label, [console, command, manifest.name, *options], status, consumer, env
        )

    suggestion, _ = run("Adoption measure text", "measure", 0)
    measured = adoption_report(run, "measure", 0)
    snippet = suggestion.decode("utf-8").replace("\r\n", "\n")
    print(snippet, end="", flush=True)
    (case,) = measured["cases"]
    budgets = tomllib.loads(snippet)["queries"]["budgets"]
    proposals = {metric["name"]: metric["proposal"] for metric in case["metrics"]}
    if (
        case["status"] != "measured"
        or budgets != proposals
        or set(budgets) != {"bytes_read", "row_groups"}
        or any(
            metric["actual"] <= 0
            or metric["proposal"]
            != {"baseline": metric["actual"], "max": metric["actual"]}
            for metric in case["metrics"]
        )
    ):
        raise RuntimeError("Direct baseline review failed: check the actual proposals")

    baseline = budgets["row_groups"]["baseline"]
    if baseline != 1:
        raise RuntimeError(f"Pinned direct row-group observation drifted: {baseline}")
    print(f"Reviewed observed row-group baseline: {baseline}", flush=True)
    policy = blocks["policy"].replace('"BASELINE_FROM_MEASURE"', str(baseline))
    # The guide's separately approved cap is policy, not an adopted proposal max.
    print("Adopted separately reviewed policy:\n" + policy, end="", flush=True)
    manifest.write_text(initial + "\n" + policy, encoding="utf-8")
    run("Adoption reviewed check text", "check", 0)
    passed = adoption_report(run, "check", 0)

    sql.write_text(blocks["cast"], encoding="utf-8")
    breached = adoption_report(run, "check", 1)
    for report, status, groups in ((passed, "pass", 1), (breached, "fail", 16)):
        (case,) = report["cases"]
        (metric,) = case["metrics"]
        if (
            case["status"] != status
            or case["row_count"] != 8
            or case["error"] is not None
            or {rule["name"]: rule["passed"] for rule in case["assertions"]}
            != {"expected_rows": True, "min_row_groups": True}
            or (
                metric["name"],
                metric["actual"],
                metric["baseline"],
                metric["limit"],
                metric["passed"],
            )
            != ("row_groups", groups, baseline, 2, status == "pass")
        ):
            raise RuntimeError(f"Unexpected scan signal for the pinned guide: {case}")

    fixture.write_bytes(b"not the reviewed fixture\n")
    invalid = adoption_report(run, "check", 2)
    (case,) = invalid["cases"]
    if case["status"] != "error" or case["error"]["code"] != "input":
        raise RuntimeError(f"Expected an input error for the replaced fixture: {case}")
    return measured, passed, breached, invalid


def main():
    with wheel_consumer() as (wheel, consumer, python, console, env):
        run_adoption(consumer, python, console, env)
        demos = consumer / "demos"
        shutil.copytree(ROOT / "examples", demos / "examples")
        sorted_stdout = b""
        for query, status in (("sorted", 0), ("shuffled", 1), ("unknown-id", 2)):
            args = ["check", "examples/scan-budget.toml", "--query", query]
            module = expect_exit(
                f"Module {query}",
                [python, "-m", "scan_budget", *args],
                status,
                demos,
                env,
            )
            entry = expect_exit(
                f"Console {query}", [console, *args], status, demos, env
            )
            if entry != module:
                raise RuntimeError(f"Console and module output differ for {query}")
            if query == "sorted":
                sorted_stdout = entry[0]

        # The Arch workflow copies only the uv binary; uv tool run is the uvx alias.
        uvx = ["uvx"] if shutil.which("uvx") else ["uv", "tool", "run"]
        output, _ = expect_exit(
            f"{' '.join(uvx)} sorted",
            [
                *uvx,
                "--isolated",
                "--python",
                python,
                "--from",
                str(wheel),
                "scan-budget",
                "check",
                "examples/scan-budget.toml",
                "--query",
                "sorted",
            ],
            0,
            demos,
            env,
        )
        if output != sorted_stdout:
            raise RuntimeError("uvx stdout differs from the installed console output")


if __name__ == "__main__":
    main()
