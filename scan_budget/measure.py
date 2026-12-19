from dataclasses import dataclass

from .metrics import COUNTERS


@dataclass(frozen=True)
class Proposal:
    baseline: int
    max: int


@dataclass(frozen=True)
class Measurement:
    metric: str
    actual: int
    proposal: Proposal | None


def validate_headroom_percent(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("expected an integer from 0 to 100")
    return value


def observations(
    values: dict[str, int], *, headroom_percent: int, propose: bool
) -> tuple[Measurement, ...]:
    measurements = []
    for metric in sorted(COUNTERS):
        actual = values.get(metric)
        if type(actual) is not int or actual < 0:
            raise ValueError(f"{metric}: measurement unavailable")
        proposal = (
            Proposal(actual, (actual * (100 + headroom_percent) + 99) // 100)
            if propose
            else None
        )
        measurements.append(Measurement(metric, actual, proposal))
    return tuple(measurements)
