"""The ``[upgrade.menu]`` table: upgrades chosen from the builder menu.

Off by default and safe by default: ``enabled = false``; ``decide_only = true`` reads the
list and logs its choice but never taps an entry; at most MAX_TOTAL_UNSUPERVISED
purchases per run until ``supervised = true`` says a purchase through the menu was
watched to its end; new buildings, the free (GRATIS) ones, walls from the menu and the
town hall are off. The town hall needs a price ceiling and the supervised milestone.
The open point of the menu is no setting (``upgrade_menu_points.OPEN_POINT``).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cocbot.errors import ConfigError

MAX_TOTAL_UNSUPERVISED = 2
MAX_TOTAL = 50
MAX_PER_HOUR = 10
MAX_RESERVE = 50_000_000
MAX_TOWN_HALL_PRICE = 50_000_000
RETRY_S = (60, 7 * 86400)


@dataclass(frozen=True)
class MenuConfig:
    enabled: bool
    # Read and choose, log ``menu_decision``, close the menu: never an entry tap.
    decide_only: bool
    # Priority groups (``upgrade_priority``), relative to the project root.
    priority_file: Path
    menu_max_per_hour: int
    menu_max_total: int
    # Reopen a list that offered nothing after this long at the latest, in seconds.
    menu_retry_s: int
    # A purchase through the menu was watched to its end (screens, payment, builder).
    supervised: bool
    heroes: bool
    # A hero is a candidate only while fewer hero rows are busy or not known idle.
    heroes_max_busy: int
    # "Neu" rows of the list (placement + green check), and the free ones among them.
    new_buildings: bool
    new_free: bool
    menu_walls: bool
    town_hall: bool
    # The highest town hall price the user allows (0: never).
    town_hall_max_price: int
    # Kept in each storage: a price must fit in what is above it.
    reserve_gold: int
    reserve_elixir: int
    reserve_dark: int

    def reserve(self, resource: str) -> int:
        """The reserve of ``resource`` ("gold", "elixir", "dark_elixir")."""
        return {
            "gold": self.reserve_gold,
            "elixir": self.reserve_elixir,
            "dark_elixir": self.reserve_dark,
        }.get(resource, 0)


class MenuSectionReader(Protocol):
    def path(self, key: str) -> Path: ...

    def boolean(self, key: str) -> bool: ...

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...


def parse_menu(section: MenuSectionReader) -> MenuConfig:
    """Every key of ``[upgrade.menu]``; a ``ConfigError`` names the one that is wrong."""
    supervised = section.boolean("supervised")
    total_limit = MAX_TOTAL if supervised else MAX_TOTAL_UNSUPERVISED
    cfg = MenuConfig(
        enabled=section.boolean("enabled"),
        decide_only=section.boolean("decide_only"),
        priority_file=section.path("priority_file"),
        menu_max_per_hour=section.integer("menu_max_per_hour", 1, MAX_PER_HOUR),
        menu_max_total=section.integer("menu_max_total", 1, total_limit),
        menu_retry_s=section.integer("menu_retry_s", *RETRY_S),
        supervised=supervised,
        heroes=section.boolean("heroes"),
        heroes_max_busy=section.integer("heroes_max_busy", 1, 6),
        new_buildings=section.boolean("new_buildings"),
        new_free=section.boolean("new_free"),
        menu_walls=section.boolean("menu_walls"),
        town_hall=section.boolean("town_hall"),
        town_hall_max_price=section.integer("town_hall_max_price", 0, MAX_TOWN_HALL_PRICE),
        reserve_gold=section.integer("reserve_gold", 0, MAX_RESERVE),
        reserve_elixir=section.integer("reserve_elixir", 0, MAX_RESERVE),
        reserve_dark=section.integer("reserve_dark", 0, MAX_RESERVE),
    )
    if cfg.new_free and not cfg.new_buildings:
        raise ConfigError("upgrade.menu.new_free: needs new_buildings = true")
    if cfg.town_hall and cfg.town_hall_max_price == 0:
        raise ConfigError("upgrade.menu.town_hall: needs a town_hall_max_price above 0")
    if cfg.town_hall and not cfg.supervised:
        raise ConfigError("upgrade.menu.town_hall: needs supervised = true")
    return cfg
