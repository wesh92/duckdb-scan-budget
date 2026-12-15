import hashlib
import json
import tomllib
from pathlib import Path

import duckdb

SQL = (Path(__file__).parent / "fixtures/selective.sql").read_text().strip()


def generate(folder):
    folder.mkdir(exist_ok=True)
    with duckdb.connect(config={"threads": 1}) as db:
        db.execute(
            "CREATE TABLE src AS SELECT i AS id, i * 3 AS payload FROM range(32768) t(i)"
        )
        db.execute("SELECT setseed(0.42)")
        for name, order in [("sorted", "id"), ("shuffled", "random(), id")]:
            path = folder / f"{name}.parquet"
            db.execute(
                f"COPY (SELECT id, payload FROM src ORDER BY {order}) TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 2048, COMPRESSION SNAPPY)",
                [str(path)],
            )
            print(name, hashlib.sha256(path.read_bytes()).hexdigest())


def test_signal(tmp_path):
    manifest = Path(__file__).resolve().parents[1] / "examples/scan-budget.toml"
    with manifest.open("rb") as source:
        byte_limits = {
            case["id"]: case["budgets"]["bytes_read"]["max"]
            for case in tomllib.load(source)["queries"]
        }
    byte_limit = byte_limits["sorted"]
    assert byte_limit == byte_limits["shuffled"]

    generate(tmp_path)
    layouts = ["sorted", "shuffled"]
    ranges = {}
    with duckdb.connect(config={"threads": 1}) as db:
        for name in layouts:
            path = str(tmp_path / f"{name}.parquet")
            assert db.execute(
                "SELECT id, payload FROM read_parquet(?) ORDER BY id", [path]
            ).fetchall() == [(i, i * 3) for i in range(32768)]
            ranges[name] = db.execute(
                "SELECT stats_min_value, stats_max_value FROM parquet_metadata(?) WHERE path_in_schema='id' ORDER BY row_group_id",
                [path],
            ).fetchall()
            print(name, ranges[name][:2])
    assert len(ranges["sorted"]) == len(ranges["shuffled"]) == 16
    assert ranges["sorted"] != ranges["shuffled"]
    readings = {name: [] for name in layouts}
    byte_reads = {name: [] for name in layouts}
    for i, order in enumerate((layouts, layouts[::-1], layouts)):
        for name in order:
            profile = tmp_path / f"{name}{i}.json"
            with duckdb.connect(config={"threads": 1}) as db:
                db.read_parquet(str(tmp_path / f"{name}.parquet")).create_view("events")
                db.execute("SET enable_profiling = 'json'")
                db.execute("SET profiling_output = ?", [str(profile)])
                assert db.execute(SQL).fetchall() == [
                    (k, k * 3) for k in range(9000, 9008)
                ]
                data = json.loads(profile.read_bytes())
                available = data["query"]["total_row_groups_to_scan"]
                readings[name].append(data["query"]["total_row_groups_scanned"])
                bytes_read = data["io"]["total_bytes_read"]
                print(
                    f"Generated {name}: groups={readings[name][-1]}/{available} "
                    f"bytes={bytes_read}"
                )
                assert available == 16
                assert type(bytes_read) is int and bytes_read > 0
                byte_reads[name].append(bytes_read)
    assert readings == {"sorted": [1] * 3, "shuffled": [16] * 3}
    for name, trials in byte_reads.items():
        assert trials == [trials[0]] * 3, f"{name}: inconsistent bytes read: {trials}"
    assert byte_reads["sorted"][0] <= byte_limit < byte_reads["shuffled"][0]


if __name__ == "__main__":
    import sys

    generate(Path(sys.argv[1]))
