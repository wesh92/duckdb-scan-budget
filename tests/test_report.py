from scan_budget.budget import compare
from scan_budget.report import line


def test_signed():
    (result,) = compare({"bytes_read": {"baseline": 2, "max": 3}}, {"bytes_read": 1})
    assert (
        line("demo", result)
        == "PASS demo bytes_read (bytes) baseline=2 actual=1 delta=-1 limit=3"
    )
