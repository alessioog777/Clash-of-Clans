"""The ``[apprentice]`` section of the configuration: the Builder's Apprentice.

Kept out of ``config.py`` (which is near its size limit); ``config.parse_config`` calls
``parse_apprentice`` with its validating section reader. Off by default.
"""

from dataclasses import dataclass
from typing import Protocol

DAY_S = 86400


class SectionReader(Protocol):
    """What ``parse_apprentice`` needs of ``config._Section``."""

    def boolean(self, key: str) -> bool: ...

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float: ...


@dataclass(frozen=True)
class ApprenticeConfig:
    # `cocbot run` looks at the apprentice only when this is true.
    enabled: bool
    # At least this long between two looks (the builder menu is opened for each).
    interval_s: int
    # After a refused call (nothing proven, everything closed): this long instead.
    backoff_s: int
    # How long a screen is waited for after a tap.
    wait_s: float


def parse_apprentice(section: SectionReader) -> ApprenticeConfig:
    return ApprenticeConfig(
        enabled=section.boolean("enabled"),
        interval_s=section.integer("interval_s", 60, 7 * DAY_S),
        backoff_s=section.integer("backoff_s", 60, 7 * DAY_S),
        wait_s=section.number("wait_s", 1, 30),
    )
