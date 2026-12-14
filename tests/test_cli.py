import shutil
import subprocess
import sys

from tests import EXAMPLES, MANIFEST


def check(*args, path=MANIFEST):
    return subprocess.run(
        [sys.executable, "-m", "scan_budget", "check", str(path), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_examples():
    before = {p: p.read_bytes() for p in EXAMPLES.rglob("*") if p.is_file()}
    assert check("--query", "sorted").returncode == 0
    bad = check("--query", "shuffled")
    assert bad.returncode == 1
    assert (
        "FAIL shuffled row_groups (groups) baseline=1 actual=16 delta=+15 limit=2"
        in bad.stdout
    )
    both = check()
    assert both.returncode == 1
    assert "passed=1 failed=1 errors=0" in both.stdout
    assert before == {p: p.read_bytes() for p in EXAMPLES.rglob("*") if p.is_file()}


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
