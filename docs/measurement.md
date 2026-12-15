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
