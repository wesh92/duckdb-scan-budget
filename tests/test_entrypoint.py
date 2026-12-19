import os
import shutil
import subprocess
import sys
import sysconfig
from functools import partial
from importlib.metadata import distribution
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_console_script_targets_shared_cli():
    entry = distribution("duckdb-scan-budget").entry_points.select(
        group="console_scripts", name="scan-budget"
    )
    assert [item.value for item in entry] == ["scan_budget.cli:main"]


@pytest.mark.parametrize(
    ("query", "status", "summary"),
    [
        ("sorted", 0, "passed=1 failed=0 errors=0"),
        ("shuffled", 1, "passed=0 failed=1 errors=0"),
        ("unknown-id", 2, "passed=0 failed=0 errors=1"),
    ],
)
def test_console_and_module_match(tmp_path, query, status, summary):
    # Exercise the launchers from the locked project install; ci/smoke_wheel.py
    # separately exercises the built wheel, without an editable project install.
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    exe = "scan-budget.exe" if os.name == "nt" else "scan-budget"
    console = Path(sysconfig.get_path("scripts")) / exe
    args = ["check", "examples/scan-budget.toml", "--query", query]
    run = partial(
        subprocess.run,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    module = run([sys.executable, "-m", "scan_budget", *args])
    assert module.returncode == status, module.stderr
    assert module.stdout.splitlines()[-1:] == [f"Queries: {summary}"]
    assert console.is_file(), f"Missing installed console script: {console}"
    installed = run([str(console), *args])
    assert (installed.returncode, installed.stdout, installed.stderr) == (
        module.returncode,
        module.stdout,
        module.stderr,
    )
