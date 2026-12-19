"""Qualification probes, not a production parser for operator profiles."""

import json
from dataclasses import replace
from pathlib import Path
from shutil import copyfile

import pytest

from scan_budget import config, runner

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "scan-budget.toml"
FILTER = "WHERE id BETWEEN 9000 AND 9007"


def parquet_path(path):
    # SQL literals for trusted, test-owned paths only.
    return "'" + path.as_posix().replace("'", "''") + "'"


def copy_inputs(tmp_path):
    sorted_case, shuffled_case = config.load(EXAMPLE)
    fixture = tmp_path / "intended" / "events.parquet"
    same_name = tmp_path / "unrelated" / fixture.name
    other = same_name.with_name("other.parquet")
    fixture.parent.mkdir()
    other.parent.mkdir()
    copyfile(sorted_case.fixture, fixture)
    copyfile(shuffled_case.fixture, same_name)
    copyfile(shuffled_case.fixture, other)
    return replace(sorted_case, fixture=fixture, sql=tmp_path / "query.sql"), {
        "fixture": fixture,
        "other": other,
        "same_basename": same_name,
    }


def operator_shape(nodes, labels):
    """Keep only the fields needed here; never print paths or raw extra_info."""
    shape = []
    for node in nodes:
        entry = {"type": node["type"]}
        extra = node["extra_info"]
        files = extra.get("Filename(s)")
        if files is not None:
            entry["filenames"] = (
                labels.get(files, "unrecognized")
                if isinstance(files, str)
                else "unrecognized"
            )
            entry["filename_type"] = type(files).__name__
        for key in ("Function", "Total Files Read"):
            if key in extra:
                entry[key] = extra[key]
        if "row_groups_scanned" in node:
            entry["row_groups_scanned"] = node["row_groups_scanned"]
        if "children" in node:
            entry["children"] = operator_shape(node["children"], labels)
        shape.append(entry)
    return shape


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node.get("children", []))


@pytest.mark.parametrize(
    ("probe", "expected_rows", "expected_scans"),
    [
        ("view", 8, [("fixture", 1)]),
        ("alias_cte", 8, [("fixture", 1)]),
        ("unrelated", 8, [("other", 16)]),
        ("same_basename", 8, [("same_basename", 16)]),
        ("mixed", 16, [("fixture", 1), ("same_basename", 16)]),
        ("mixed_wrong_only", 8, [("same_basename", 16)]),
        ("metadata_count", None, []),
        ("eliminated", 0, []),
        ("multifile_limit", 1, []),
    ],
)
def test_operator_evidence(tmp_path, monkeypatch, probe, expected_rows, expected_scans):
    case, paths = copy_inputs(tmp_path)
    view = f"SELECT id, payload FROM events {FILTER}"
    unrelated = {
        label: f"SELECT id, payload FROM read_parquet({parquet_path(paths[label])}) {FILTER}"
        for label in ("other", "same_basename")
    }
    wrong, intended = (parquet_path(paths[k]) for k in ("same_basename", "fixture"))
    eliminated = "SELECT id, payload FROM events WHERE FALSE"
    queries = {
        "view": view,
        "alias_cte": f"WITH src AS ({view}) SELECT s.id, s.payload FROM src AS s",
        "unrelated": unrelated["other"],
        "same_basename": unrelated["same_basename"],
        "mixed": f"{view} UNION ALL {unrelated['same_basename']}",
        "mixed_wrong_only": f"{eliminated} UNION ALL {unrelated['same_basename']}",
        "metadata_count": "SELECT count(*) FROM events",
        "eliminated": eliminated,
        "multifile_limit": (
            f"SELECT filename FROM read_parquet([{wrong}, {intended}], filename=true) LIMIT 1"
        ),
    }
    case.sql.write_text(queries[probe], encoding="utf-8")
    profiles = []
    read_profile = runner.read_profile

    def capture(path, sql):
        profile = read_profile(path, sql)
        profiles.append(profile)
        return profile

    monkeypatch.setattr(runner, "read_profile", capture)
    if probe == "metadata_count":
        with pytest.raises(ValueError, match="cannot read DuckDB profile") as error:
            runner.run(case)
        assert isinstance(error.value.__cause__, FileNotFoundError)
        print(json.dumps({"probe": probe, "profile": "not written"}))
        return

    rows, counters = runner.run(case)
    (profile,) = profiles
    labels = {
        spelling: label
        for label, path in paths.items()
        for spelling in (str(path), path.as_posix())
    }
    # Compare the full display value for this controlled input; do not parse it
    # as an authoritative list or treat either name as ``files actually read``.
    for first in (str(paths["same_basename"]), paths["same_basename"].as_posix()):
        for second in (str(case.fixture), case.fixture.as_posix()):
            labels[f"{first}, {second}"] = ["same_basename", "fixture"]
    shape = operator_shape(profile["operator"], labels)
    print(json.dumps({"probe": probe, "operators": shape}))
    assert len(rows) == expected_rows
    scans = [node for node in walk(shape) if node["type"] == "TABLE_SCAN"]
    if probe == "multifile_limit":
        # In this controlled query the virtual filename identifies the returned
        # row, and the operator reports reading one file, yet lists both paths.
        assert Path(rows[0][0]).resolve() == paths["same_basename"].resolve()
        (scan,) = scans
        assert scan["filenames"] == ["same_basename", "fixture"]
        assert scan["Total Files Read"] == "1"
        assert scan["row_groups_scanned"] > 0
    else:
        assert sorted(
            (s["filenames"], s["row_groups_scanned"]) for s in scans
        ) == sorted(expected_scans)
        if probe == "eliminated":
            assert counters["row_groups"] == 0
            assert any(node["type"] == "EMPTY_RESULT" for node in walk(shape))


@pytest.mark.parametrize("value", ["true", "false"])
def test_manifest_rejects_unqualified_fixture_assertion(tmp_path, value):
    manifest = tmp_path / "scan-budget.toml"
    manifest.write_text(
        EXAMPLE.read_text(encoding="utf-8")
        + f"\n[queries.assertions]\nmin_row_groups = 1\nrequire_fixture_scan = {value}\n",
        encoding="utf-8",
    )
    with pytest.raises(
        ValueError,
        match=r"queries\[1\]\.assertions: .*unexpected fields.*require_fixture_scan",
    ):
        config.load(manifest)
