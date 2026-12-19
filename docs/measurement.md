# Layout experiment

## Cross-target logical regeneration

Run `uv run --locked pytest -qs tests/test_layout_signal.py::test_signal`. To
write candidate files for separate review, run
`uv run --locked python tests/test_layout_signal.py candidates` from the project
root, using a new directory outside `examples/fixtures`. This command generates
files and prints their digests; it does not qualify or promote them.

One thread for writes and reads; other settings at engine defaults. The source is
32,768 BIGINT pairs `(id, 3 * id)` starting at zero. COPY uses Snappy and 2,048
rows per group, ordered by id or by `random(), id` after `setseed(0.42)`.
The test compares both files against all 32,768 source rows ordered by id and
requires 16 id ranges per file with distinct layouts. The first two id ranges
in the reference were 0–2047 and 2048–4095 versus 32–32762 and 19–32747.

Each layout is scanned three times in alternating layout order, with a fresh
in-memory connection, `events` view and JSON profile each time. Every scan must
return the eight ordered pairs (9000, 27000) through (9007, 27021) and see 16
available groups. The sorted file must scan exactly 1 group; the shuffled file,
exactly 16. Each `io.total_bytes_read` must be a positive integer and repeat
exactly for that file. Sorted must read at or below the example manifest's
shared inclusive maximum of 40,000 bytes and shuffled must read above it.
Generated SHA-256s and per-trial counters are printed for diagnosis, not used
as platform-specific snapshots.

The tested Windows x64 reference (CPython 3.13.9, DuckDB 2.0.1, local disk)
regenerated both pinned digests; the tested Linux wheel did not. Cross-reading
the files on both targets showed that the byte counts follow the generated files,
not the reader. The exact reason the Snappy output differs is unverified.

## SQL-only regression on the pinned sorted file

`examples/sql-regression.toml` uses the same sorted Parquet file, digest,
`events` relation, and row-group budget for both queries (baseline 1, inclusive
maximum 2). `direct` uses the original `BETWEEN` predicate; `cast_filter` casts
`id` to `VARCHAR` before comparing it to the eight string literals. The SQL
predicate is the only change to the workload.

```bash
uv run --locked python -m scan_budget check examples/sql-regression.toml --query direct
uv run --locked python -m scan_budget check examples/sql-regression.toml --query cast_filter
uv run --locked pytest -q -s tests/test_sql_regression.py
```

Each query returns the same ordered pairs (9000, 27000) through (9007, 27021).
Both pass the workload assertions (exactly eight rows and at least one group).
`direct` exits **0**; `cast_filter` is the negative control and exits **1** solely
because it exceeds the group maximum. The assertions check cardinality and
query-wide work; the test compares the actual result values separately.

Observed on Windows x64 with DuckDB 2.0.1, in three trials alternating which
query ran first and using a fresh connection and profile for every execution:

| Trial order | Row groups (`direct` / `cast_filter`) | Bytes read (`direct` / `cast_filter`) |
|---|---:|---:|
| direct → cast_filter | 1 / 16 | 32,869 / 280,112 |
| cast_filter → direct | 1 / 16 | 32,869 / 280,112 |
| direct → cast_filter | 1 / 16 | 32,869 / 280,112 |

The regression test requires one group for `direct` and more than two for
`cast_filter`. Bytes are recorded for diagnosis, not budgeted or treated as a
portable requirement. This observation applies to this predicate, file, and
engine version; it does not imply that all casts defeat pruning.

## Immutable pinned scans

The checked-in files are verified against these exact SHA-256s:

- sorted: `90ce0435e73c4c71c86b12950f8916d8620738509d971ed910fc28ba0650415d`
- shuffled: `5742f61ac15ea8d7cdab9d895084261d81f97f7e38de0fae4c8eb0e8f56813bd`

The pinned scans must return the same eight ordered rows and exact counters
below, recorded on the Windows reference and confirmed on all three hosted
targets. Only the selective query contributes to each profile; no COPY,
metadata inspection or validation query contributes to these readings.

| Run | Layout | `query.total_row_groups_scanned` | `query.total_row_groups_to_scan` | `io.total_bytes_read` |
|---:|---|---:|---:|---:|
| 1 | sorted | 1 | 16 | 32869 |
| 2 | shuffled | 16 | 16 | 246854 |
| 3 | shuffled | 16 | 16 | 246854 |
| 4 | sorted | 1 | 16 | 32869 |
| 5 | sorted | 1 | 16 | 32869 |
| 6 | shuffled | 16 | 16 | 246854 |

The sorted file skips 15 groups. Every shuffled group overlaps the filter.
Both demo cases use the sorted baseline of 1 group and 32,869 bytes and inclusive
maxima of 2 groups and 40,000 bytes. The sorted demo exits **0** and the shuffled
negative control exceeds both limits and exits **1**. Bytes are DuckDB's query
I/O reads, not `query.total_bytes_scanned`, physical disk traffic, file size or
result size. Available groups are context only. No operator counters are added.
Qualify other runners against the same pinned contract before adoption.

## Fixture-specific scan evidence

**Deferred on DuckDB 2.0.1.** The JSON profile can identify the source of
simple single-file scans, but it does not reliably tie positive row-group
work to an exact file in a multi-file scan. In the `LIMIT 1` control, one
`READ_PARQUET` operator lists both the unrelated file and the verified fixture
in `extra_info["Filename(s)"]`, a display string. It reports one file read
and positive `row_groups_scanned`, but the only returned row comes from the
unrelated file. A filename appearing on an operator with positive work is
therefore not proof that the named file did that work. A standalone
metadata-only count did not write a profile; missing evidence is not zero work.

Reproduce the sanitized operator shapes with the checked-in DuckDB pin using
`uv run --locked pytest -q -s tests/test_scan_evidence.py tests/test_assertions.py`.
The probe runs through the normal query and profile reader, using temporary
copies of the pinned files. The labels below stand for exact paths in the
controlled queries, not basenames; no SQL, raw profiles, absolute paths, or
result values are printed.

| Probe | Observed scan shape and row-group work |
|---|---|
| Intended view; alias/CTE | `PARQUET_SCAN`: fixture, 1 group |
| Unrelated local file | `READ_PARQUET`: unrelated file, 16 groups |
| Same basename in another directory | `READ_PARQUET`: other path, 16 groups |
| Mixed `UNION ALL` | Two operators: fixture, 1 group; other path, 16 groups |
| Mixed with the intended branch eliminated | Only the other path's scan remains, 16 groups |
| Standalone metadata-only count | No profile written |
| Eliminated filter | `EMPTY_RESULT`, no scan operator, 0 groups query-wide |
| One multi-file operator with `LIMIT 1` | Both paths listed, one file read, positive groups not attributed to a path |

`require_fixture_scan` remains an unknown manifest field, even when set to
`false`. Report schema v1 supports two alternatives:
`expected_rows` (exact result cardinality, not result
correctness) and `min_row_groups` (an inclusive minimum over the whole query,
not over the fixture). The digest checks the fixture bound to the view, not
whether the SQL actually scans it. A different file can satisfy row-count and
query-wide scan assertions. Test result values separately and review trusted
SQL when fixture identity matters.

## Historical hosted CI qualification

[GitHub Actions run 49369064329](https://github.com/wesh92/duckdb-scan-budget/actions/runs/49369064329)
checked `0c2c729d036f3d2e9a4ec69e45f53a76ed2d80d6` with uv 0.13.6,
CPython 3.13.9 and DuckDB 2.0.1, all x64. Each runner passed the locked install,
Ruff lint and Ruff format checks. The pinned demo returned sorted exit **0** and
shuffled exit **1**; the workflow treats the latter as the expected control.

| Runner image (observed build) | Full pytest suite | Generated sorted bytes | Generated shuffled bytes |
|---|---|---:|---:|
| `windows-2025-vs2026` (`20261207.335.1`, label `windows-2025`) | 33 passed | 32,869 | 246,854 |
| `ubuntu-24.04` (`20261129.29.1`) | 32 passed, 1 failed | 32,866 | 246,853 |
| Arch Linux `base` container on `ubuntu-24.04` (`20261129.29.1`) | 32 passed, 1 failed | 32,866 | 246,853 |

The Arch Linux x86-64 container image digest is
`sha256:0324bd70c1c4b19f8fbaf4e3e288445ca85fda2b511567e8696e6c395e6c6917`.
It received the tracked source archive and uv, with no host bind mounts.

On all three runners, three fresh executions per **pinned** layout matched
the exact rows and counters above. The generated-file experiment also returned
the expected rows and groups on all three trials, but on Ubuntu and Arch the
digests differed from the pinned files and byte reads were 3 lower for sorted
and 1 lower for shuffled. Both Linux targets failed the **then-current**
exact-byte assertion for regenerated files; only Windows fully qualified.
[Run 49369366165](https://github.com/wesh92/duckdb-scan-budget/actions/runs/49369366165)
repeated that outcome at `119d24014dd554a3b5601ffb3050b552e0c796e3`.
These runs do not qualify the revised regeneration test on hosted CI. The
pinned fixtures, exact pinned scan readings and budgets are unchanged.
