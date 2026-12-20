from dataclasses import dataclass, field
from typing import Callable

from .events import DAY, nonempty

SEVERITIES = (1, 2, 3)
DAYS_PER_WEEK = 7
DEFAULT_COOLDOWN = DAYS_PER_WEEK * DAY
DAILY_BUDGET = 20


@dataclass(frozen=True)
class Finding:
    issue: str
    severity: int
    summary: str
    uncertain: bool = field(default=False, kw_only=True)

    def __post_init__(self):
        if type(self.uncertain) is not bool:
            raise ValueError("Expected boolean uncertainty")
        nonempty(self.issue, self.summary)
        if type(self.severity) is not int or self.severity not in SEVERITIES:
            raise ValueError("Severity must be 1, 2 or 3")


@dataclass(frozen=True)
class Sensor:
    name: str
    version: str
    topics: tuple
    cooldown: int
    daily_calls: int
    observe: Callable


def sensor(name, *topics, version="1", cooldown=DEFAULT_COOLDOWN, daily_calls=DAILY_BUDGET):
    nonempty(name, version, *topics)
    if not topics or any(type(n) is not int or n < 0 for n in (cooldown, daily_calls)):
        raise ValueError("Supply topics and nonnegative integer limits")
    return lambda fn: Sensor(name, version, topics, cooldown, daily_calls, fn)


class Unavailable(Exception):
    """Raise when the sensor lacks evidence. The result remains unknown."""
