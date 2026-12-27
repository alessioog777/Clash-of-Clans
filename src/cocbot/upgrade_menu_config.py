"""The ``[upgrade.menu]`` table: upgrades chosen from the builder menu.

Off by default and safe by default: ``enabled = false``; ``decide_only = true`` reads the
list and logs its choice but never taps an entry; at most MAX_TOTAL_UNSUPERVISED
purchases per run until ``supervised = true`` says a purchase through the menu was
watched to its end; new buildings, the free (FREE) ones, walls from the menu and the
town hall are off. The free ones (``new_free``) stand on their own: paid "New" rows
stay off without ``new_buildings``. The town hall needs a price ceiling and the
supervised milestone.
The open point of the menu is no setting (``upgrade_menu_points.OPEN_POINT``).
"""

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from cocbot.errors import ConfigError

MAX_TOTAL_UNSUPERVISED = 2
MAX_TOTAL = 50
MAX_PER_HOUR = 10
MAX_RESERVE = 50_000_000
MAX_TOWN_HALL_PRICE = 50_000_000
RETRY_S = (60, 7 * 86400)
MAX_WALLS_PER_CALL = 50
MAX_WALLS_PER_HOUR = 300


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
    # Paid "New" rows of the list (placement + green check); the free (FREE) ones, on
    # their own (``upgrade_menu_place``).
    new_buildings: bool
    new_free: bool
    menu_walls: bool
    # While gold or elixir is at least farm.full_fraction full: walls before buildings,
    # bought in one call until that storage is below walls_until_fraction.
    walls_first_when_full: bool
    walls_until_fraction: float
    walls_max_per_call: int
    walls_max_per_hour: int
    # Nothing but walls is bought from the menu (``only_walls``).
    walls_only: bool
    # The last free builder is for the walls while the list has a wall to upgrade.
    walls_keep_builder: bool
    # Spend the wall rings of a wall's bar (the dearest wall row) before any resource.
    use_wall_rings: bool
    # Buy the whole row a wall stands in at once ("Select Row"), when it fits.
    walls_select_row: bool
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

    @property
    def walls(self) -> bool:
        """Walls may be bought from the menu."""
        return self.menu_walls or self.walls_first_when_full

    def only_walls(self) -> "MenuConfig":
        """This menu buying walls from full storages and nothing else, whatever its other
        switches say (``walls_only``, ``cocbot run --walls-only``)."""
        return replace(
            self, enabled=True, decide_only=False, walls_only=True, walls_first_when_full=True,
            walls_keep_builder=False, heroes=False, new_buildings=False, new_free=False,
            town_hall=False,
        )  # fmt: skip


class MenuSectionReader(Protocol):
    def path(self, key: str) -> Path: ...

    def boolean(self, key: str) -> bool: ...

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float: ...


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
        walls_first_when_full=section.boolean("walls_first_when_full"),
        walls_until_fraction=section.number("walls_until_fraction", 0, 1),
        walls_max_per_call=section.integer("walls_max_per_call", 1, MAX_WALLS_PER_CALL),
        walls_max_per_hour=section.integer("walls_max_per_hour", 1, MAX_WALLS_PER_HOUR),
        walls_only=section.boolean("walls_only"),
        walls_keep_builder=section.boolean("walls_keep_builder"),
        use_wall_rings=section.boolean("use_wall_rings"),
        walls_select_row=section.boolean("walls_select_row"),
        town_hall=section.boolean("town_hall"),
        town_hall_max_price=section.integer("town_hall_max_price", 0, MAX_TOWN_HALL_PRICE),
        reserve_gold=section.integer("reserve_gold", 0, MAX_RESERVE),
        reserve_elixir=section.integer("reserve_elixir", 0, MAX_RESERVE),
        reserve_dark=section.integer("reserve_dark", 0, MAX_RESERVE),
    )
    if cfg.town_hall and cfg.town_hall_max_price == 0:
        raise ConfigError("upgrade.menu.town_hall: needs a town_hall_max_price above 0")
    if cfg.town_hall and not cfg.supervised:
        raise ConfigError("upgrade.menu.town_hall: needs supervised = true")
    return cfg.only_walls() if cfg.walls_only else cfg
