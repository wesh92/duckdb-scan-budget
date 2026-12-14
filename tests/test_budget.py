import pytest

from scan_budget.budget import compare


@pytest.mark.parametrize(
    "baseline,actual,passed",
    [(1, 2, True), (1, 3, True), (1, 4, False), (2, 1, True), (0, 0, True)],
)
def test_max(baseline, actual, passed):
    (result,) = compare(
        {"row_groups": {"baseline": baseline, "max": 3}}, {"row_groups": actual}
    )
    assert result.passed is passed
    assert result.delta == actual - baseline


def test_multi():
    budgets = {key: {"baseline": 1, "max": 2} for key in ["row_groups", "bytes_read"]}
    assert (
        sum(not r.passed for r in compare(budgets, {"row_groups": 2, "bytes_read": 3}))
        == 1
    )
    with pytest.raises(ValueError, match="bytes_read"):
        compare(budgets, {"row_groups": 1})
