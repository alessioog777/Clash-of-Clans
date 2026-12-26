"""The ``[farm]`` section of the configuration: when ``cocbot run --attack`` attacks.

Kept out of ``config.py`` (which is near its size limit); ``config.parse_config`` calls
``parse_farm`` with its validating section reader.
"""

from dataclasses import dataclass, field
from typing import Protocol

# The storages the farm looks at, in the order of the HUD.
STORAGE_NAMES = ("gold", "elixir", "dark_elixir")
MAX_CAPACITY = 100_000_000


@dataclass(frozen=True)
class FarmConfig:
    # Minimum time from the start of one attack to the start of the next, in seconds. The
    # army is not read in the village: this is what gives it time to be trained.
    min_interval_s: float
    # Attacks per run of ``cocbot run --attack`` and per sliding hour.
    max_attacks: int
    max_attacks_per_hour: int
    # A battle whose troop bar shows fewer troop units than this is ended before anything
    # is deployed (free) and counts as skipped. 0 = never skip.
    min_troops: int
    # A storage counts as full from this fraction of its capacity on.
    full_fraction: float
    # Capacities of the storages; 0 = not known, its bar tells then (``storage_fill``).
    gold_capacity: int
    elixir_capacity: int
    dark_elixir_capacity: int
    # While every storage is full: seconds between two attacks (they still
    # bring ore, the star bonus and event points). 0 = no attack while all are full.
    full_interval_s: float = 0.0
    # The storages whose capacity the bot read in the game (``account``), not the user's: no
    # key of the file.
    looked_up: tuple[str, ...] = field(default=(), metadata={"key": False})

    def capacity(self, name: str) -> int:
        if name not in STORAGE_NAMES:
            raise ValueError(f"unknown storage {name!r}")
        return getattr(self, f"{name}_capacity")


class SectionReader(Protocol):
    """What ``parse_farm`` needs of ``config._Section``."""

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float: ...


def parse_farm(section: SectionReader) -> FarmConfig:
    return FarmConfig(
        min_interval_s=section.number("min_interval_s", 0, 86400),
        max_attacks=section.integer("max_attacks", 1, 1000),
        max_attacks_per_hour=section.integer("max_attacks_per_hour", 1, 60),
        min_troops=section.integer("min_troops", 0, 1000),
        full_fraction=section.number("full_fraction", 0, 1, low_open=True),
        gold_capacity=section.integer("gold_capacity", 0, MAX_CAPACITY),
        elixir_capacity=section.integer("elixir_capacity", 0, MAX_CAPACITY),
        dark_elixir_capacity=section.integer("dark_elixir_capacity", 0, MAX_CAPACITY),
        full_interval_s=section.number("full_interval_s", 0, 86400),
    )
