#!/usr/bin/env bash
set -euo pipefail

run_expect() {
    local label=$1 expected=$2 actual=0
    shift 2
    "$@" || actual=$?
    printf '%s: exit %s (expected %s)\n' "$label" "$actual" "$expected"
    if [[ $actual != "$expected" ]]; then
        failed=1
    fi
}

failed=0
uv --version
run_expect 'Locked install' 0 uv sync --locked
if [[ $failed != 0 ]]; then
    exit "$failed"
fi

# The wheel build and isolated install may need uncached build/runtime dependencies.
run_expect 'Installed wheel smoke' 0 uv run --locked python ci/smoke_wheel.py

run=(uv run --locked --offline)
"${run[@]}" python --version
run_expect 'Full pytest suite' 0 "${run[@]}" pytest -q -s
run_expect 'Ruff lint' 0 "${run[@]}" ruff check .
run_expect 'Ruff format' 0 "${run[@]}" ruff format --check .
run_expect 'Sorted demo' 0 "${run[@]}" python -m scan_budget check examples/scan-budget.toml --query sorted
run_expect 'Shuffled demo (negative control)' 1 "${run[@]}" python -m scan_budget check examples/scan-budget.toml --query shuffled
run_expect 'Direct SQL demo' 0 "${run[@]}" python -m scan_budget check examples/sql-regression.toml --query direct
run_expect 'Cast-filter SQL demo (negative control)' 1 "${run[@]}" python -m scan_budget check examples/sql-regression.toml --query cast_filter
exit "$failed"
