# First use: measure locally, enforce in CI

## 1. Install a candidate wheel outside the checkout

Ask a maintainer for the wheel, its source commit, and its SHA-256 through a
trusted channel. Verify the wheel digest before installing it; use the hashing
example below with the wheel path in place of the fixture path. For this
walkthrough also ask for a copy of the pinned `examples/fixtures/sorted.parquet`.
The wheel does not include SQL, fixtures or test dependencies. A maintainer
can build it with `uv build --wheel` from the tool checkout. No package
upload is needed.

Create an empty project directory outside the tool checkout. From that directory,
with uv and Python 3.13 available, run:

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv "/path/to/duckdb_scan_budget-0.1.0.dev0-py3-none-any.whl"
```

Replace the example path with your wheel's path. Activate `.venv` with
`source .venv/bin/activate` in a POSIX shell, or `.venv\Scripts\Activate.ps1` in
PowerShell. Alternatively, invoke `.venv/bin/scan-budget` on POSIX or
`.venv\Scripts\scan-budget.exe` on Windows directly. No `PYTHONPATH` or tool
source tree is needed. The wheel installs its required DuckDB 2.0.1 runtime.

## 2. Pair a query with a local fixture

Copy the pinned Parquet file to `data/events.parquet` in your new project. Save
the following UTF-8 SQL as `sql/events.sql`. It reads the `events` relation
registered from the manifest's fixture.

<!-- adoption: direct -->
```sql
SELECT id, payload
FROM events
WHERE id BETWEEN 9000 AND 9007
ORDER BY id;
```

Save this as `hash_fixture.py` and run `python hash_fixture.py` from the project
root. Use the activated environment's Python (or its full path).

<!-- adoption: digest -->
```python
from hashlib import file_digest
from pathlib import Path

with Path("data/events.parquet").open("rb") as fixture:
    print(file_digest(fixture, "sha256").hexdigest())
```

Create `scan-budget.toml` and replace `REPLACE_WITH_SHA256` with the printed hex
digest. Start without any budgets.

<!-- adoption: manifest -->
```toml
duckdb_version = "2.0.1"

[[queries]]
id = "events_range"
sql = "sql/events.sql"
fixture = "data/events.parquet"
sha256 = "REPLACE_WITH_SHA256"
relation = "events"
```

Each query needs a unique ID, a simple relation name, one trusted SELECT, and
local SQL and fixture paths relative to the manifest (no URLs or globs). Use
small results: all rows are fetched before the profile is read. For your own
project, substitute your SQL, local Parquet and digest. Keep a stable, approved
fixture; don't recalculate its hash to bypass an unexpected input error.

## 3. Measure and review in two steps

```sh
scan-budget measure scan-budget.toml
scan-budget measure scan-budget.toml --format json
```

`measure` takes one observation per selected query and reports `row_groups` and
`bytes_read`. Text stdout contains one commented `[queries.budgets]` snippet per
successful query; the summary is on stderr. Review each snippet for its matching
`[[queries]]` entry. Several snippets are not one concatenated manifest. Neither
format edits your files. With default headroom the proposed `max` equals the
observation. `--headroom-percent N` (integer 0–100) rounds the suggested max up;
this is a proposal, not approval.

1. **Review the baseline.** Confirm the intended fixture, SQL and answer in
   separate correctness tests, and confirm the observed counters are repeatable.
   Don't treat a zero counter as missing or as an approved baseline. Investigate
   work eliminated by the optimizer, queries that never scanned, and the meaning
   of each counter. Zero stays zero even with headroom.
2. **Approve the limit separately.** `baseline` records the reviewed observation;
   `max` is the inclusive limit you are willing to enforce. For this demo, keep
   only the row-group budget and approve **2** groups (one more than the
   pinned direct scan). Leave bytes unbudgeted; this isolates the SQL regression
   to the group limit. In your project, justify each cap independently of the
   proposal and require separate review for any increase.

Append the following under the same query, replacing the quoted placeholder
(including its quotes) with the integer from the measured `row_groups.baseline`.
If a budget or assertion table already exists, edit it rather than adding a
second table. Keep the reviewed manifest in version control.

<!-- adoption: policy -->
```toml
[queries.assertions]
expected_rows = 8
min_row_groups = 1

[queries.budgets]
row_groups = { baseline = "BASELINE_FROM_MEASURE", max = 2 }
```

Use `expected_rows` for a known cardinality, including zero when valid. Use
`min_row_groups` when the workload must do some scan work; omit it (or allow
zero) if the optimizer can legitimately avoid scanning. Group counters are
query-wide. The pinned profiler cannot reliably attribute positive scan work to
a specific file in mixed scans, so `require_fixture_scan` is not supported;
see [the evidence](measurement.md#fixture-specific-scan-evidence). A digest
verifies the configured input's bytes, not that it did the work. Eight rows can
still contain the wrong values: test the full expected results separately.

## 4. Check, then exercise the negative controls

```sh
scan-budget check scan-budget.toml
scan-budget check scan-budget.toml --format json
```

The reviewed, unchanged query exits **0**. In the disposable project, replace
`sql/events.sql` with the following predicate variant and rerun `check` without
changing the policy:

<!-- adoption: cast -->
```sql
SELECT id, payload FROM events
WHERE CAST(id AS VARCHAR) IN ('9000','9001','9002','9003','9004','9005','9006','9007')
ORDER BY id;
```

On this pinned fixture, it returns the same eight ordered pairs but scans 16
row groups instead of one. Assertions pass and the group limit fails: exit
**1**. This is a negative control, not a claim about all casts.

Next, replace only your disposable `data/events.parquet` copy with a text file,
leaving the recorded digest unchanged. The check now exits **2** with an input
error before executing that query. Restore the known-good file and direct SQL
before checking again. Don't edit or regenerate the shared demonstration file.

## 5. Gate CI with `check`, not `measure`

On any provider, check out your project, install the same reviewed wheel in a
fresh Python 3.13 environment as above, and use its command as the gate. For
example, after activation in a POSIX CI shell:

```sh
scan-budget check scan-budget.toml --format json > scan-budget-report.json
```

Use the process exit status as the step result: **0** passed, **1** policy
failed, **2** error. Don't mask nonzero statuses or recalculate the verdict from
metrics. If your provider supports artifact collection after failure, retain
`scan-budget-report.json` separately without replacing the check's status.
Dispatched runs produce one newline-terminated UTF-8 document, with
`schema_version` 1 and an `exit_code` matching the process status. It includes
observations, verdicts and safe diagnostics, not raw SQL, result rows or
profiles. See [report v1](report-v1.schema.json). CLI usage errors go to stderr
with exit 2 and do not produce a report.

Only run reviewed SQL and fixtures on jobs without credentials or sensitive
mounts. This is not a sandbox. CI should never adopt a proposal, rewrite a
fixture digest or raise a limit automatically.
