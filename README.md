# DuckDB scan budget

Catch expensive DuckDB queries before they merge.

A query can still return the right rows while reading far more data. Measure a
trusted query, review its baseline and limits, then enforce the reviewed TOML
policy in CI.

## Use it in your project

Start with the [first-use guide](docs/adoption.md). It uses a locally built wheel
in a clean Python 3.13 environment, with no source checkout in the consumer
project. It walks through `measure`, baseline and limit review, and a
provider-neutral CI check with a JSON report.

## Try the two demos as a maintainer

Both comparisons return the same eight ordered `(id, payload)` pairs: IDs 9000
through 9007, with payload `3 * id`. These are the observed row-group counts for
the pinned inputs and DuckDB 2.0.1:

| Demo | Passing case | Intentional negative control |
| --- | --- | --- |
| [Parquet layout](examples/scan-budget.toml): same SQL, different layout | `sorted`: 1 group, exit 0 | `shuffled`: 16 groups, exit 1 |
| [SQL regression](examples/sql-regression.toml): same sorted file, different predicate | `direct`: 1 group, exit 0 | `cast_filter`: 16 groups, exit 1 (row-group limit only) |

From the repository root with uv and the project's Python 3.13 pin:

```sh
uv sync --locked
uv run --locked scan-budget check examples/scan-budget.toml --query sorted
uv run --locked scan-budget check examples/sql-regression.toml --query direct
```

Run the negative controls separately; each is expected to exit **1**:

```sh
uv run --locked scan-budget check examples/scan-budget.toml --query shuffled
uv run --locked scan-budget check examples/sql-regression.toml --query cast_filter
```

Repeat `--query ID` to select several cases. Omitting it checks the entire
manifest in order. **Each full demo intentionally exits 1** because it includes
its negative control. In your project, exit **0** means pass, **1** is a budget
or assertion failure, and **2** is an input, SQL, or measurement error. Errors
take precedence over breaches; valid selected cases still run unless the
manifest itself is invalid.

## Maintainer qualification

`bash ci/qualify.sh` runs the demo controls, the isolated wheel smoke, the tests
and Ruff. GitHub Actions runs it on Windows, Ubuntu, and a digest-pinned Arch
Linux container. See [measurement and regeneration](docs/measurement.md) for
exact pinned readings and how to qualify a fixture or engine change without
replacing checked-in files or relaxing limits. These demos do not establish a
portable byte count for a new workload or a guarantee about other predicates.

Run only trusted SQL and fixtures in isolated jobs without credentials or
sensitive mounts. DuckDB's fresh connection is not a sandbox. Test result
correctness separately; scan counters and row counts do not prove it.
