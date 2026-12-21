"""The ``[upgrade]`` section of the configuration: ``cocbot upgrade`` and ``run --upgrade``.

Kept out of ``config.py`` (near its size limit); ``config.parse_config`` calls
``parse_upgrade`` with its validating section reader. Every error is an
``UpgradeConfigError``, a ``ConfigError`` (exit code 2) and a ``ValueError``, naming the
field.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Protocol

from cocbot.errors import ConfigError, UpgradeConfigError
from cocbot.upgrade_menu_config import MenuConfig, MenuSectionReader, parse_menu

# The town hall levels the game data knows about are checked when the cap is computed.
MAX_TOWN_HALL = 20
# More upgrades in one run than this are a mistake whatever the configuration says.
MAX_UPGRADES_CEILING = 50
RESOURCE_NAMES = ("gold", "elixir", "dark_elixir")


@dataclass(frozen=True)
class UpgradeConfig:
    # Geometry: wall points, the deselect point and the view probe (relative to the root).
    layout_file: Path
    # The town hall level of the village; 0 = not set, the routine refuses to run.
    town_hall_level: int
    # What an upgrade may be paid with: gold and/or elixir (``upgrade_layout`` refuses
    # dark elixir).
    resources: tuple[str, ...]
    # Upgrades per run of ``cocbot run --upgrade`` and per sliding hour.
    max_upgrades: int
    max_upgrades_per_hour: int
    # Minimum time between two upgrades of a run, in seconds.
    min_interval_s: float
    # Pause after each tap before the next look, in seconds.
    after_tap_s: float
    # How long the routine looks for the paid upgrade after the confirm, in seconds.
    verify_s: float
    # ``[upgrade.menu]``: upgrades chosen from the builder menu (off by default).
    menu: MenuConfig


class SectionReader(Protocol):
    """What ``parse_upgrade`` needs of ``config._Section``."""

    def path(self, key: str) -> Path: ...

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float: ...

    def string_list(self, key: str) -> tuple[str, ...]: ...

    def table(self, key: str, cls: type) -> MenuSectionReader: ...


def parse_upgrade(section: SectionReader) -> UpgradeConfig:
    try:
        resources = section.string_list("resources")
        if not resources or any(name not in RESOURCE_NAMES for name in resources):
            raise ConfigError(
                f"upgrade.resources: must be a non-empty list of {', '.join(RESOURCE_NAMES)}"
            )
        if len(set(resources)) != len(resources):
            raise ConfigError("upgrade.resources: must not repeat a resource")
        return UpgradeConfig(
            layout_file=section.path("layout_file"),
            town_hall_level=section.integer("town_hall_level", 0, MAX_TOWN_HALL),
            resources=resources,
            max_upgrades=section.integer("max_upgrades", 1, MAX_UPGRADES_CEILING),
            max_upgrades_per_hour=section.integer("max_upgrades_per_hour", 1, 60),
            min_interval_s=section.number("min_interval_s", 0, 86400),
            after_tap_s=section.number("after_tap_s", 0.2, 10),
            verify_s=section.number("verify_s", 1, 60),
            menu=parse_menu(section.table("menu", MenuConfig)),
        )
    except UpgradeConfigError:
        raise
    except ConfigError as exc:
        raise UpgradeConfigError(str(exc)) from exc


def _wall_levels(town_hall_level: int) -> list:
    """The game data's wall levels that a town hall of ``town_hall_level`` allows."""
    from cocdata import load_buildings

    if type(town_hall_level) is not int or not 1 <= town_hall_level <= MAX_TOWN_HALL:
        raise UpgradeConfigError(
            f"upgrade.town_hall_level: must be set (1..{MAX_TOWN_HALL}), got {town_hall_level!r}"
        )
    levels = [
        level
        for level in load_buildings()["wall"].levels
        if level.town_hall_required <= town_hall_level
    ]
    if not levels:
        raise UpgradeConfigError(
            f"upgrade.town_hall_level: the game data has no wall level for {town_hall_level}"
        )
    return levels


def wall_cost_cap(town_hall_level: int) -> int:
    """The highest full (not discounted) wall upgrade cost of any wall level that a town
    hall of ``town_hall_level`` allows, from the game data. A price above it is not a
    wall's."""
    return max(level.cost for level in _wall_levels(town_hall_level))


@cache
def max_wall_level(town_hall_level: int) -> int:
    """The highest wall level a town hall of ``town_hall_level`` allows (TH12: 13): a wall
    at it has no upgrade until the town hall is upgraded."""
    return max(level.level for level in _wall_levels(town_hall_level))
