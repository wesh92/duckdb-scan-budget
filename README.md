# DuckDB scan budget

Catch a Parquet layout regression even when the SQL still returns the right rows.
The included query returns the same eight rows from two pinned files. Sorting by
key lets DuckDB read one row group; shuffling makes it read all sixteen.

## Run from the repository root

Install uv and use the project's Python 3.13 pin. Both Parquet files are included.
For a provider-neutral CI job, run these steps in order and stop on any failure:

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m scan_budget check examples/scan-budget.toml --query sorted
```

Run the negative control separately (expected **exit 1**, already asserted in pytest):

```sh
uv run --locked python -m scan_budget check examples/scan-budget.toml --query shuffled
```

```text
FAIL shuffled bytes_read (bytes) baseline=32869 actual=246854 delta=+213985 limit=40000
FAIL shuffled row_groups (groups) baseline=1 actual=16 delta=+15 limit=2
Queries: passed=0 failed=1 errors=0
```

Repeat `--query ID` to select several cases. Omit it to check every case once in
manifest order (including the intentional failure in this demo). Exit **0** means
all selected cases passed, **1** means a limit was exceeded, and **2** means an
input, SQL or measurement error, including an empty or unknown selection. A bad
manifest stops the run. Individual execution errors go to stderr and take precedence
over breaches; other selected cases still run.

## Define a check

Copy [the example manifest](examples/scan-budget.toml). Set `duckdb_version` to
`2.0.1`. Each `[[queries]]` needs a unique `id`, a UTF-8 `sql` file containing one
SELECT, a local Parquet `fixture`, its `sha256`, and a simple `relation` identifier
used by the SQL. Both paths are relative to the manifest; URLs and globs are not
supported. Use small result sets: the runner fetches all rows before reading the
query profile. It checks work, not result correctness; test expected rows separately.

In `[queries.budgets]` configure `row_groups`, `bytes_read`, or both. Each requires
nonnegative integers `baseline` (reviewed measurement) and `max` (inclusive limit).
Delta is actual minus baseline in the same units. An increase can pass; **every**
actual must be at or below its limit. Missing measurements are errors, not zeros.

## Reproducibility and review

- Use only trusted project SQL and inputs in isolated jobs without credentials or
  sensitive mounts. A fresh DuckDB connection is not a sandbox. Remote reads and
  S3 accounting are outside the contract.
- [Measurements](docs/measurement.md) define the qualification readings.
  GitHub Actions checks Windows, Ubuntu and an Arch Linux container; it uses
  `bash ci/qualify.sh` to check both demo exit codes as well as the full suite
  and Ruff checks. Qualify other runners before using the gate; do not bypass
  the tests if the filesystem or engine reports different byte counts.
- For fixture changes, generate candidates separately, compare full logical data,
  group ranges and ordered query results, and review each SHA-256 before replacing
  the pinned files. For engine changes, update the project pin, lock, version check
  and manifest together; repeat the experiment and inspect raw profile paths.
- Review new observations against the sorted reference independently of limits.
  Keep both demo cases on the same reference and require a separate justification
  for changing a maximum. `check` never updates the manifest or the fixtures.
