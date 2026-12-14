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
counters are added. These observations do not establish portability to another
filesystem or runner; qualify each with the exact-value tests before adoption.
