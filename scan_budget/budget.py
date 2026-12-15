from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    metric: str
    baseline: int
    actual: int
    limit: int

    @property
    def passed(self):
        return self.actual <= self.limit

    @property
    def delta(self):
        return self.actual - self.baseline


def compare(budgets, values) -> list[Result]:
    results = []
    for name, limits in sorted(budgets.items()):
        actual = values.get(name)
        if type(actual) is not int or actual < 0:
            raise ValueError(f"{name}: measurement unavailable")
        results.append(Result(name, limits["baseline"], actual, limits["max"]))
    return results
