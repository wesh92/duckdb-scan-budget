import pytest

from scan_budget.metrics import extract


def test_top_level_only():
    profile = {
        "query": {"total_row_groups_scanned": 0, "total_row_groups_to_scan": 16},
        "operator": [{"total_row_groups_scanned": 3}],
    }
    assert extract(profile, ["row_groups"]) == {"row_groups": 0}
    with pytest.raises(ValueError, match="bytes_read"):
        extract(profile, ["bytes_read"])
    with pytest.raises(ValueError, match="unknown"):
        extract(profile, ["unknown"])


@pytest.mark.parametrize("value", [None, False, -1, 1.0, "2", {}])
def test_invalid(value):
    with pytest.raises(ValueError, match="row_groups"):
        extract({"query": {"total_row_groups_scanned": value}}, ["row_groups"])
