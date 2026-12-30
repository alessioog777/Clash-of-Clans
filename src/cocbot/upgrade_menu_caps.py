"""What an upgrade may cost: the game data's price of exactly the level a row upgrades to.

The level badge of a list row is the level the upgrade reaches (the queen's badge 49 is
"to Level 49"); its cost in ``cocdata`` is the only price a row may show. A running
event halves every price (17.12.: all 20 rows of the list at exactly half): the list
price must then be exactly the half, never merely below the full cost. A row whose name
or level the game data does not know has no cap and is never bought.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache

# The resources of the game data; "free" is a FREE row.
PAID = ("gold", "elixir", "dark_elixir")
FREE = "free"


@dataclass(frozen=True)
class Item:
    """One upgradable thing of the game data: its id, its collection ("building",
    "trap", "hero") and the (cost, resource) of every level."""

    id: str
    collection: str
    levels: Mapping[int, tuple[int, str]]
    # The build time of every level, in seconds.
    build_s: Mapping[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class CapTable:
    items: Mapping[str, Item]
    by_name: Mapping[str, str]

    def resolve(self, name: str) -> str | None:
        """The game data id of the (English) list name; None when unknown."""
        return self.by_name.get(name)

    def collection(self, item_id: str) -> str | None:
        item = self.items.get(item_id)
        return item.collection if item else None

    def count(self, collection: str) -> int:
        """How many things of ``collection`` ("building", "trap", "hero") the game has."""
        return sum(1 for item in self.items.values() if item.collection == collection)

    def cost(self, item_id: str, level: int | None) -> tuple[int, str] | None:
        """(full cost, resource) of upgrading ``item_id`` to ``level``; None: unknown."""
        item = self.items.get(item_id)
        if item is None or level is None:
            return None
        return item.levels.get(level)

    def build_time(self, item_id: str, level: int | None) -> int | None:
        """The build time of ``item_id`` at ``level`` in seconds; None: unknown."""
        item = self.items.get(item_id)
        if item is None or level is None:
            return None
        return item.build_s.get(level)


def _seconds(level: object) -> int:
    """The build time of a building or trap level, the upgrade time of a hero's."""
    seconds = getattr(level, "build_time_seconds", None)
    return int(getattr(level, "upgrade_time_seconds", 0) if seconds is None else seconds)


@cache
def game_caps() -> CapTable:
    """The caps of every building, trap and hero of ``cocdata``."""
    from cocdata import load_game_data

    data = load_game_data()
    items: dict[str, Item] = {}
    for collection, table in (
        ("building", data.buildings),
        ("trap", data.traps),
        ("hero", data.heroes),
    ):
        for item_id, item in table.items():
            levels = {level.level: (level.cost, level.resource) for level in item.levels}
            times = {level.level: _seconds(level) for level in item.levels}
            items[item_id] = Item(item_id, collection, levels, times)
    by_name = {}
    for collection in (data.buildings, data.traps, data.heroes):
        for item_id, item in collection.items():
            if item.name:
                by_name[item.name] = item_id
    return CapTable(items, by_name)


def expected_price(cost: int, discount: float | None) -> int | None:
    """The price a row shows for ``cost`` under ``discount`` (0.0: none, 0.5: half);
    None when the discount is unknown or does not give a whole price."""
    if discount is None or not 0 <= discount < 1:
        return None
    paid = Fraction(cost) * (1 - Fraction(discount).limit_denominator(100))
    return int(paid) if paid.denominator == 1 else None


def price_problem(
    caps: CapTable,
    item_id: str,
    level: int | None,
    price: int | None,
    resource: str,
    discount: float | None,
) -> str:
    """Why ``price`` in ``resource`` is not the game data's price of ``item_id`` at
    ``level`` ("" when it is exactly that price, or exactly its discounted part)."""
    known = caps.cost(item_id, level)
    if known is None:
        return "no_cap"
    cost, paid_with = known
    if resource == FREE:
        return "" if cost == 0 and not price else "free_not_free"
    if resource != paid_with:
        return "resource_mismatch"
    if price is None:
        return "no_price"
    expected = expected_price(cost, discount)
    if expected is None:
        return "discount_unknown"
    if price != expected:
        return "price_not_cap"
    return ""
