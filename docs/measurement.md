# Layout experiment

Windows x64, CPython 3.13.9, DuckDB 2.0.1, local disk. Reproduce with
`uv run --locked pytest -qs tests/test_layout_signal.py`. To create candidates
without overwriting approved files, run `uv run --locked python tests/test_layout_signal.py candidates` in the project root with a new directory name.

One thread for writes and reads; other settings at engine defaults. The source is
32,768 BIGINT pairs `(id, 3 * id)` starting at zero. COPY uses Snappy and 2,048
rows per group, ordered by id or by `random(), id` after `setseed(0.42)`.
Both files matched the entire source ordered by id. The first two id ranges
were 0–2047 and 2048–4095 versus 32–32762 and 19–32747.

SHA-256 as generated and pinned:

- sorted: `90ce0435e73c4c71c86b12950f8916d8620738509d971ed910fc28ba0650415d`
- shuffled: `5742f61ac15ea8d7cdab9d895084261d81f97f7e38de0fae4c8eb0e8f56813bd`

Each execution created a new in-memory connection and `events` view before
turning on JSON profiling. We fetched all eight ordered pairs (9000, 27000)
through (9007, 27021) and immediately read that execution's unique profile.
No COPY, metadata inspection or validation query contributed to these readings.

| Run | Layout | `query.total_row_groups_scanned` | `query.total_row_groups_to_scan` | `io.total_bytes_read` |
|---:|---|---:|---:|---:|
| 1 | sorted | 1 | 16 | 32869 |
| 2 | shuffled | 16 | 16 | 246854 |
| 3 | shuffled | 16 | 16 | 246854 |
| 4 | sorted | 1 | 16 | 32869 |
| 5 | sorted | 1 | 16 | 32869 |
| 6 | shuffled | 16 | 16 | 246854 |

The sorted file can skip 15 groups. Every shuffled group overlaps the filter.
The fixed maximum of 2 permits one extra group but rejects the negative control.
Storage reads were also stable, so the demo allows 40,000 bytes. These are
DuckDB's query I/O reads, not `query.total_bytes_scanned`, physical disk
traffic, file size or result size. Available groups are context only. No operator
counters are added. Qualify other filesystems and runners with exact-value tests
before adoption.

## Hosted CI qualification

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

On all three runners, three fresh executions per **pinned** layout returned the
same eight ordered rows and the same counters: sorted **1 group, 32,869 bytes**;
shuffled **16 groups, 246,854 bytes**. The generated-file experiment also repeated
three times and returned the expected rows and groups (1 of 16 versus 16 of 16).
On Ubuntu and Arch the generated files had different SHA-256 digests from the
pinned files, and byte reads were 3 lower for sorted and 1 lower for shuffled.
This is a discrepancy in the regeneration experiment, not in reads of the pinned
files. `tests/test_layout_signal.py::test_signal` failed its exact-byte assertion
on both Linux targets; only the Windows image passed the full qualification.
No budgets, pinned fixtures, or expected byte readings were changed.
