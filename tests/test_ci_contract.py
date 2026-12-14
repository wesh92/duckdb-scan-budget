import shutil
import subprocess
import sys

from tests import EXAMPLES, MANIFEST


def test_standalone_inputs(tmp_path):
    # Exercise the documented entry point without the developer's repo or plan.
    for name in ("scan_budget", "examples"):
        shutil.copytree(
            EXAMPLES.parent / name,
            tmp_path / name,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    manifest = "examples/" + MANIFEST.name
    sql = tmp_path / "examples/queries/selective.sql"
    assert (
        sql.read_text()
        == (EXAMPLES.parent / "tests/fixtures/selective.sql").read_text()
    )
    for name, status in [("sorted", 0), ("shuffled", 1)]:
        result = subprocess.run(
            [sys.executable, "-m", "scan_budget", "check", manifest, "--query", name],
            cwd=tmp_path,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == status, result.stderr
        assert "errors=0" in result.stdout
    sql.write_text("SELECT invalid_column FROM events")
    result = subprocess.run(
        [sys.executable, "-m", "scan_budget", "check", manifest],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "errors=2" in result.stdout and "invalid_column" in result.stderr
