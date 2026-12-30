"""The builder menu as the input of a decision engine: ``MenuRow`` and ``MenuSnapshot``.

The field names are those of the richer engine being built in ``cocplan`` (MenuRow:
name, kind, count, target_level, price, resource, busy, locked; MenuSnapshot: rows,
complete, resources, storage_caps, free_builders, total_builders, town_hall_level,
event_discount), so that engine can replace ``upgrade_priority`` behind ``choose``.
``snapshot`` turns the reader's union of pages into one, row for row: the n-th row of
the snapshot is the n-th row of the listing (the flow finds the chosen row by it).

Words: kind "building", "hero", "new", "wall", "town_hall", "unknown"; resource "gold",
"elixir", "dark_elixir" (the game data's names), "free" (FREE), "gem", "unknown". A row
of an upgrade in progress is busy (``busy`` True) whatever its name.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from cocbot.upgrade_menu_layout import Resource, RowKind
from cocbot.upgrade_menu_listing import MenuListing
from cocbot.upgrade_menu_names import NAMES
from cocbot.upgrade_menu_vision import MenuRow as ReadRow

KINDS = {
    RowKind.BUILDING: "building",
    RowKind.HERO: "hero",
    RowKind.NEW: "new",
    RowKind.WALL: "wall",
    RowKind.TOWN_HALL: "town_hall",
}
RESOURCES = {
    Resource.COIN: "gold",
    Resource.ELIXIR: "elixir",
    Resource.DARK: "dark_elixir",
    Resource.GEM: "gem",
    Resource.FREE: "free",
    Resource.UNKNOWN: "unknown",
}
TOWN_HALL_NAME = "Town Hall"
# The discount of a running event: every priced row carries the green sale tag.
EVENT_DISCOUNT = 0.5
# A module of the Crafting Station (its plain rows, the module on a subtitle line) is not
# on sale: live 22.12. its rows had no tag while every other priced row had one.
NEVER_ON_SALE = "crafting_station"


@dataclass(frozen=True)
class MenuRow:
    # The English list name (the game data's ``name``); "" when not read.
    name: str
    kind: str
    count: int | None
    # The level the upgrade reaches (the badge; 1 for a new building; the town hall's
    # yellow level).
    target_level: int | None
    price: int | None
    resource: str
    # False only when the idle layout is proven; None: not known.
    busy: bool | None
    locked: bool | None


@dataclass(frozen=True)
class MenuSnapshot:
    rows: tuple[MenuRow, ...]
    # The list was read to its proven end (``upgrade_menu_listing``).
    complete: bool
    # What each storage holds and can hold ("gold", "elixir", "dark_elixir"); None:
    # not read.
    resources: Mapping[str, int | None]
    storage_caps: Mapping[str, int | None]
    free_builders: int | None
    total_builders: int | None
    town_hall_level: int
    # 0.0: no sale; 0.5: every price halved; None: the rows disagree.
    event_discount: float | None
    # What this call may still buy: a wall (the wall budget is left), a row that is
    # not a wall (the menu's purchase limits leave room). The chooser skips the rest.
    walls_allowed: bool = True
    buildings_allowed: bool = True


def busy_heroes(rows: Iterable[MenuRow], heroes: int) -> int:
    """How many of the game's ``heroes`` may be upgrading: every hero row not proven idle,
    and the busy rows whose name is not read, but no more of those than there are heroes
    without a row of their own. A hero stands in the list once: one offered as idle is not
    in progress (live 30.12.: four Army Camps and a Scattershot, their names unread, held
    back six idle heroes)."""
    rows = tuple(rows)
    own = [row for row in rows if row.kind == "hero"]
    named = {row.name for row in own if row.name}
    unread = sum(1 for row in rows if row.kind == "unknown" and row.busy is True)
    maybe = sum(1 for row in own if row.busy is not False)
    return maybe + min(unread, max(0, heroes - len(named)))


def list_name(row: ReadRow) -> str:
    if row.kind is RowKind.TOWN_HALL:
        return TOWN_HALL_NAME
    if row.name_id is None or row.name_id not in NAMES:
        return ""
    return NAMES[row.name_id][0]


def plan_row(row: ReadRow) -> MenuRow:
    """One reader row in the engine's words."""
    kind = KINDS.get(row.kind, "unknown")
    if row.kind is RowKind.NEW:
        level: int | None = 1
    elif row.kind is RowKind.TOWN_HALL:
        level = row.th_level
    else:
        level = row.badge
    return MenuRow(
        name=list_name(row) if kind != "unknown" else "",
        kind=kind,
        count=row.count,
        target_level=level,
        price=row.price,
        resource=RESOURCES[row.resource],
        busy=row.busy,
        locked=row.locked,
    )


def event_discount(rows: tuple[ReadRow, ...]) -> float | None:
    """EVENT_DISCOUNT when every priced row has the sale tag, 0.0 when none has, None
    when they disagree (or no row has a price). An untagged module row of the Crafting
    Station (NEVER_ON_SALE) says nothing about the event; an unread row still counts."""
    tags = {
        row.sale
        for row in rows
        if row.price is not None
        and row.resource in (Resource.COIN, Resource.ELIXIR, Resource.DARK)
        and not (
            row.kind is RowKind.BUILDING and row.name_id == NEVER_ON_SALE and row.sale is False
        )
    }
    if tags == {True}:
        return EVENT_DISCOUNT
    if tags == {False}:
        return 0.0
    return None


def snapshot(
    listing: MenuListing,
    *,
    resources: Mapping[str, int | None],
    storage_caps: Mapping[str, int | None],
    builders: tuple[int, int] | None,
    town_hall_level: int,
    walls_allowed: bool = True,
    buildings_allowed: bool = True,
) -> MenuSnapshot:
    """The engine's view of one read of the list; ``builders`` is "F/T" (None: unread)."""
    free, total = builders if builders is not None else (None, None)
    return MenuSnapshot(
        rows=tuple(plan_row(row) for row in listing.rows),
        complete=listing.complete,
        resources=dict(resources),
        storage_caps=dict(storage_caps),
        free_builders=free,
        total_builders=total,
        town_hall_level=town_hall_level,
        event_discount=event_discount(listing.rows),
        walls_allowed=walls_allowed,
        buildings_allowed=buildings_allowed,
    )
