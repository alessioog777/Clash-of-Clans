"""Which row of the builder menu to upgrade: a simple, swappable priority. Pure but for
the FREE items (``refuse_free``) and the rows (``refuse_row``: MAX_DIALOG_MISSES dialogs that
failed their check) refused in this run.

``UpgradeChooser.choose(snapshot) -> MenuDecision`` is the whole interface; the flow
knows nothing else, so the richer engine of ``cocplan`` can take this one's place.
``PriorityChooser`` ranks the rows by ``config/upgrade_priority.toml`` (``load_priority``)
and takes the first row that may be bought now:

* only a complete list (read to its proven end); a free builder (a wall needs none);
* a row of the town hall whose level is not the configured one + 1 stops everything
  (``disable``: the menu path waits for the configuration to change);
* a candidate is an idle row (busy and locked proven False) whose name the game data
  knows, of a group of the table (walls: only with menu_walls, after every group;
  heroes: only with heroes and fewer busy-or-unknown hero rows than heroes_max_busy (a
  busy row whose name is not read counts as a hero: the upgrades in progress at the top
  of the list may be a hero's);
  "New": only with new_buildings), with a price that is exactly the game data's price
  of its level (``upgrade_menu_caps``) and fits in its storage above the reserve; a
  building or hero only when its dialog's title can be checked (``dialog_known``, else
  ``no_dialog_title``: chosen first, it would abort every call at its dialog);
* a FREE "New" row (``_free``, only with new_free, on its own): BEFORE every other row
  (walls first included), in no group of the table, idle, one of ``FREE_ITEMS`` (the game
  data gives cost 0 to gem-priced ones too: the first Builder's Hut, a hero's level 1),
  known to the game data at cost 0, not refused in this run (``refuse_free``: a
  placement that did not show or was not confirmed leaves the list to the other rows
  for the rest of the run); it needs no resource, nor a builder when the game data
  builds it at once, and the menu's purchase limits do not hold it back (no purchase);
* the town hall only by ``town_hall_problem`` (``upgrade_priority_th``);
* a wall row (``_wall``): after every other row, the LOWEST level first; its price is
  exactly the game data's price of its badge (the game data's gold, whether the row
  shows the coin or the drop: the game shows the drop while elixir is the fuller), a
  level the town hall allows (``wall_cost_cap``); it is paid from the fullest of
  ``wall_resources`` (gold, elixir: ``[upgrade] resources``) that holds the price above
  its reserve and is at least ``wall_min_fill`` full (``farm.full_fraction``; below it:
  ``not_full``); the decision names it (``pay``). With ``walls_first_when_full`` such a
  wall comes BEFORE every other row, and only with a free builder (the game wants one);
* with ``walls_keep_builder`` the last free builder is for the walls (``_kept``): while a
  wall may still be upgraded, whatever the storages hold, no other row but a FREE one is
  bought with it (``KEPT_FOR_WALLS``);
* what the call may still buy (``walls_allowed``, ``buildings_allowed`` of the snapshot:
  the wall budget, the menu's purchase limits): the other rows are ``wall_limit`` or
  ``menu_limit``, so a wall at its limits never hides a building, nor the reverse;
* ``wall_rows`` gives the walls of a snapshot that may be bought from one storage at a
  lower fill (``walls_until_fraction``): the walls bought after the first in one call.
"""

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from cocbot.errors import UpgradeConfigError
from cocbot.upgrade_config import wall_cost_cap
from cocbot.upgrade_menu_caps import FREE, PAID, CapTable, price_problem
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_snapshot import MenuRow, MenuSnapshot, maybe_busy_hero
from cocbot.upgrade_priority_th import town_hall_problem

NEW, HEROES = "new", "heroes"
# Why a row waits for a second free builder (``walls_keep_builder``).
KEPT_FOR_WALLS = "the last free builder is for the walls"
# The rank of a FREE "New" row: before walls first (-1) and every group.
FREE_RANK = -2
# The only FREE "New" rows that are placed: the game data's cost 0 alone does not tell a
# free building from a gem-priced one (builder_hut 1, the heroes' level 1, bobs_hut).
FREE_ITEMS = frozenset({"crafting_station"})
# So often a row may open a window that is not its dialog (a Supercharge, "Poison Spell
# Tower"): three aborts in a row end the menu for the run, so the next row gets the third.
MAX_DIALOG_MISSES = 2
# What a wall from the menu may be paid with (its row shows the coin).
WALL_PAY = ("gold", "elixir")
# Ids that belong to no group: they have rules of their own.
NEVER_IN_GROUPS = frozenset({"wall", "town_hall"})


@dataclass(frozen=True)
class PriorityTable:
    groups: tuple[str, ...]
    members: Mapping[str, tuple[str, ...]]

    def rank(self, kind: str, item_id: str) -> tuple[int, int] | None:
        """(group position, position in the group) of a row; None: in no group."""
        for position, group in enumerate(self.groups):
            if (group == NEW) != (kind == "new"):
                continue
            if item_id in self.members[group]:
                return position, self.members[group].index(item_id)
        return None


@dataclass(frozen=True)
class MenuDecision:
    """The row to upgrade (its index in the snapshot) or None, and why; ``rejected``
    gives every other row's reason, ``disable`` stops the menu path for the run."""

    index: int | None
    item: str | None
    reason: str
    rejected: tuple[tuple[int, str], ...] = ()
    disable: bool = False
    # The resource that pays (None: the row's own; a wall: gold or elixir).
    pay: str | None = None


class UpgradeChooser(Protocol):
    def choose(self, snapshot: MenuSnapshot) -> MenuDecision: ...

    def refuse_free(self, item: str) -> None: ...

    def refuse_row(self, item: str, level: int | None) -> None: ...


def is_free_row(kind: str, resource: str | None, item: str | None) -> bool:
    """A FREE "New" row of ``FREE_ITEMS``: the only kind placed without a price."""
    return kind == "new" and resource == FREE and item in FREE_ITEMS


@runtime_checkable
class WallPicker(Protocol):
    @property
    def wall_min_fill(self) -> float: ...

    def wall_rows(
        self, snapshot: MenuSnapshot, *, pay: str | None, min_fill: float
    ) -> list[tuple[int, int]]: ...


def _fail(path: Path, message: str) -> UpgradeConfigError:
    return UpgradeConfigError(f"{path}: {message}")


def parse_priority(data: Mapping[str, object], caps: CapTable, path: Path) -> PriorityTable:
    """The table of already-parsed TOML ``data``; every id is checked against ``caps``."""
    if set(data) != {"groups", "group"}:
        raise _fail(path, "must have exactly the keys groups and group")
    groups, table = data["groups"], data["group"]
    if not isinstance(groups, list) or not groups or any(type(g) is not str for g in groups):
        raise _fail(path, "groups: must be a non-empty list of group names")
    if not isinstance(table, Mapping):
        raise _fail(path, "group: must be a table")
    if len(set(groups)) != len(groups) or set(groups) != set(table):
        raise _fail(path, "groups: must name every group of [group] exactly once")
    members: dict[str, tuple[str, ...]] = {}
    seen: dict[str, str] = {}
    for group in groups:
        ids = table[group]
        if not isinstance(ids, list) or not ids or any(type(i) is not str for i in ids):
            raise _fail(path, f"group.{group}: must be a non-empty list of ids")
        if len(set(ids)) != len(ids):
            raise _fail(path, f"group.{group}: an id stands twice")
        for item_id in ids:
            collection = caps.collection(item_id)
            if collection is None:
                raise _fail(path, f"group.{group}: unknown id {item_id!r}")
            if item_id in NEVER_IN_GROUPS:
                raise _fail(path, f"group.{group}: {item_id!r} belongs to no group")
            if (collection == "hero") != (group == HEROES):
                raise _fail(path, f"group.{group}: heroes only in {HEROES!r} ({item_id!r})")
            if group != NEW and item_id in seen:
                raise _fail(path, f"group.{group}: {item_id!r} is in {seen[item_id]!r} too")
            if group != NEW:
                seen[item_id] = group
        members[group] = tuple(ids)
    return PriorityTable(tuple(groups), members)


def load_priority(path: Path, caps: CapTable) -> PriorityTable:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise _fail(path, f"cannot be read: {exc}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise _fail(path, f"invalid TOML: {exc}") from exc
    return parse_priority(data, caps, path)


class PriorityChooser:
    def __init__(
        self,
        table: PriorityTable,
        cfg: MenuConfig,
        caps: CapTable,
        *,
        wall_resources: tuple[str, ...] = ("gold",),
        wall_min_fill: float = 0.0,
        dialog_known: Callable[[str], bool] = lambda item: True,
    ) -> None:
        self._table = table
        self._cfg = cfg
        self._caps = caps
        self._wall_pay = tuple(name for name in wall_resources if name in WALL_PAY)
        self._wall_min_fill = wall_min_fill
        self._dialog_known = dialog_known
        self._free_refused: set[str] = set()
        self._dialog_misses: list[tuple[str, int | None]] = []

    def refuse_free(self, item: str) -> None:
        """``item``'s FREE row is not chosen again in this run (its placement failed)."""
        self._free_refused.add(item)

    def refuse_row(self, item: str, level: int | None) -> None:
        """``item``'s row to ``level`` opened a dialog that failed its check."""
        self._dialog_misses.append((item, level))

    @property
    def wall_min_fill(self) -> float:
        """The fill a storage needs before it pays the first wall of a call."""
        return self._wall_min_fill

    def choose(self, snapshot: MenuSnapshot) -> MenuDecision:
        if not snapshot.complete:
            return MenuDecision(None, None, "the list was not read to its end")
        halls = [i for i, row in enumerate(snapshot.rows) if row.kind == "town_hall"]
        if len(halls) > 1:
            return MenuDecision(None, None, "more than one town hall row")
        for index in halls:
            level = snapshot.rows[index].target_level
            if level is not None and level != snapshot.town_hall_level + 1:
                return MenuDecision(
                    None,
                    None,
                    f"menu_th_mismatch: the list offers town hall level {level}, the "
                    f"configured level is {snapshot.town_hall_level}",
                    disable=True,
                )
        idle = snapshot.free_builders is not None and snapshot.free_builders >= 1
        kept = self._kept(snapshot)
        hero_busy = sum(1 for row in snapshot.rows if maybe_busy_hero(row))
        ranked: list[tuple[tuple[float, ...], int, str, str | None]] = []
        rejected: list[tuple[int, str]] = []
        for index, row in enumerate(snapshot.rows):
            if row.kind == "town_hall":
                continue
            if row.kind == "new" and row.resource == FREE:
                (key, item, why), pay = self._free(row, index, snapshot, idle), None
            elif row.kind == "wall" and self._cfg.walls and not snapshot.walls_allowed:
                key, item, why, pay = None, None, "wall_limit", None
            elif row.kind == "wall" and self._cfg.walls:
                key, item, why, pay = self._wall(row, index, snapshot, idle)
            elif row.kind != "wall" and not snapshot.buildings_allowed:
                key, item, why, pay = None, None, "menu_limit", None
            elif not idle:
                key, item, why, pay = None, None, "no free builder", None
            elif kept and row.kind != "wall":
                key, item, why, pay = None, None, KEPT_FOR_WALLS, None
            else:
                (key, item, why), pay = self._candidate(row, index, snapshot, hero_busy), None
            if why:
                rejected.append((index, why))
            else:
                assert key is not None and item is not None
                ranked.append((key, index, item, pay))
        for index in halls:
            why = town_hall_problem(snapshot, index, self._cfg, self._caps)
            if not why and not snapshot.buildings_allowed:
                why = "menu_limit"
            if not why and kept:
                why = KEPT_FOR_WALLS
            if not why and any(key[0] == FREE_RANK for key, _, _, _ in ranked):
                why = "lower priority"
            if not why:
                return MenuDecision(index, "town_hall", "town hall", tuple(rejected))
            rejected.append((index, why))
        rejected.sort()
        if not ranked:
            why = "nothing eligible" if idle else "no free builder"
            if any(reason == KEPT_FOR_WALLS for _, reason in rejected):
                why = KEPT_FOR_WALLS
            return MenuDecision(None, None, why, tuple(rejected))
        key, index, item, pay = min(ranked)
        others = tuple(
            sorted(rejected + [(i, "lower priority") for _, i, _, _ in ranked if i != index])
        )
        group = self._group_of(snapshot.rows[index], int(key[0]))
        return MenuDecision(index, item, f"priority {group}/{item}", others, pay=pay)

    def _kept(self, snapshot: MenuSnapshot) -> bool:
        """The one free builder is kept for a wall of the list that may be upgraded, or for
        one that is not read well enough to tell."""
        if not (self._cfg.walls_keep_builder and self._cfg.walls):
            return False
        return snapshot.free_builders == 1 and any(
            row.kind == "wall"
            and (
                self._wall_problem(row, snapshot) in ("", "price_not_cap")
                or self._wall_unread(row, snapshot)
            )
            for row in snapshot.rows
        )

    def _wall_unread(self, row: MenuRow, snapshot: MenuSnapshot) -> bool:
        """A part of the wall ``row`` was not read, and what was read does not rule the
        wall out: it is not locked, not in progress, not above the town hall's walls."""
        if row.locked or row.busy:
            return False
        if None not in (row.price, row.resource, row.target_level, row.busy, row.locked):
            return False
        item = self._caps.resolve(row.name)
        try:
            allowed = wall_cost_cap(snapshot.town_hall_level)
        except UpgradeConfigError:
            return False
        if item is None or row.target_level is None:
            return item is not None and (row.price is None or row.price <= allowed)
        cost = self._caps.cost(item, row.target_level)
        return cost is not None and cost[0] <= allowed

    def _group_of(self, row: MenuRow, position: int) -> str:
        if position == FREE_RANK:
            return "free"
        if position < 0:
            return "walls_first"
        return "walls" if position >= len(self._table.groups) else self._table.groups[position]

    def _free(
        self, row: MenuRow, index: int, snapshot: MenuSnapshot, idle: bool
    ) -> tuple[tuple[float, ...] | None, str | None, str]:
        """(rank key, game data id, "") of a FREE "New" row that may be placed now;
        (None, None, why) otherwise."""
        none: tuple[None, None] = (None, None)
        if not self._cfg.new_free:
            return *none, "free_off"
        item = self._caps.resolve(row.name)
        if item is None:
            return *none, "not_in_game_data"
        if not is_free_row(row.kind, row.resource, item):
            return *none, "free_not_allowed"
        if item in self._free_refused:
            return *none, "free_refused"
        if row.busy is not False or row.locked is not False:
            return *none, "busy"
        why = price_problem(
            self._caps, item, row.target_level, row.price, FREE, snapshot.event_discount
        )
        if why:
            return *none, why
        if not idle and self._caps.build_time(item, row.target_level) != 0:
            return *none, "no free builder"
        return (FREE_RANK, 0, 0.0, 0, index), item, ""

    def _candidate(
        self, row: MenuRow, index: int, snapshot: MenuSnapshot, hero_busy: int
    ) -> tuple[tuple[float, ...] | None, str | None, str]:
        """(rank key, game data id, "") of a candidate; (None, None, why) otherwise."""
        cfg = self._cfg
        none: tuple[None, None] = (None, None)
        if row.kind not in ("building", "hero", "new", "wall"):
            return *none, row.kind
        if row.kind == "wall" and not cfg.walls:
            return *none, "walls_off"
        if row.kind == "hero" and not cfg.heroes:
            return *none, "heroes_off"
        if row.kind == "hero" and hero_busy >= cfg.heroes_max_busy:
            return *none, "heroes_busy"
        if row.kind == "new" and not cfg.new_buildings:
            return *none, "new_off"
        item = self._caps.resolve(row.name)
        if item is None:
            return *none, "not_in_game_data"
        if row.kind == "wall":
            rank: tuple[int, int] | None = (len(self._table.groups), 0)
        else:
            rank = self._table.rank(row.kind, item)
        if rank is None:
            return *none, "not_in_priority"
        if row.busy is not False or row.locked is not False:
            return *none, "busy"
        if row.resource == FREE and not (row.kind == "new" and cfg.new_free):
            return *none, "free_off"
        if row.resource not in (*PAID, FREE):
            return *none, f"resource_{row.resource}"
        if row.target_level is None:
            return *none, "no_level"
        why = price_problem(
            self._caps, item, row.target_level, row.price, row.resource, snapshot.event_discount
        )
        if why:
            return *none, why
        fill = 0.0
        if row.resource != FREE:
            assert row.price is not None
            held = snapshot.resources.get(row.resource)
            if held is None:
                return *none, "storage_unknown"
            if row.price > held - cfg.reserve(row.resource):
                return *none, "too_expensive"
            capacity = snapshot.storage_caps.get(row.resource)
            fill = held / capacity if capacity else 0.0
        if row.kind in ("building", "hero") and not self._dialog_known(item):
            return *none, "no_dialog_title"
        if self._dialog_misses.count((item, row.target_level)) >= MAX_DIALOG_MISSES:
            return *none, "dialog_refused"
        return (rank[0], rank[1], -fill, row.price or 0, index), item, ""

    def _wall_problem(self, row: MenuRow, snapshot: MenuSnapshot) -> str:
        """Why the wall ``row`` may not be bought whatever pays it ("" when it may)."""
        item = self._caps.resolve(row.name)
        if item is None:
            return "not_in_game_data"
        if row.busy is not False or row.locked is not False:
            return "busy"
        if row.resource not in WALL_PAY or row.price is None:
            return f"resource_{row.resource}"
        if row.target_level is None:
            return "no_level"
        cost = self._caps.cost(item, row.target_level)
        try:
            allowed = wall_cost_cap(snapshot.town_hall_level)
        except UpgradeConfigError:
            return "town_hall_unset"
        # Before the price: a level that cannot be bought stays so whatever price was read.
        if cost is not None and cost[0] > allowed:
            return "wall_over_town_hall"
        # The game data's own resource (gold): the row may show the drop instead.
        paid_with = cost[1] if cost is not None else row.resource
        why = price_problem(
            self._caps, item, row.target_level, row.price, paid_with, snapshot.event_discount
        )
        return why or ("wall_over_town_hall" if cost is None else "")

    def _payer(
        self, price: int, snapshot: MenuSnapshot, min_fill: float, only: str | None = None
    ) -> tuple[str | None, str]:
        """(the fullest storage that pays ``price`` at ``min_fill``, "") or (None, why)."""
        fills: list[tuple[float, int, str]] = []
        why = "too_expensive"
        unknown = False
        for order, name in enumerate(self._wall_pay):
            if only is not None and name != only:
                continue
            held, capacity = snapshot.resources.get(name), snapshot.storage_caps.get(name)
            if held is None or not capacity:
                unknown = True
                continue
            if price > held - self._cfg.reserve(name):
                continue
            if held / capacity < min_fill:
                why = "not_full"
                continue
            fills.append((-held / capacity, order, name))
        if not fills:
            return None, "storage_unknown" if unknown else why
        return min(fills)[2], ""

    def _wall(
        self, row: MenuRow, index: int, snapshot: MenuSnapshot, idle: bool
    ) -> tuple[tuple[float, ...] | None, str | None, str, str | None]:
        """(rank key, "wall", "", the resource that pays) of a wall row that may be
        bought now; (None, None, why, None) otherwise."""
        none: tuple[None, None] = (None, None)
        why = self._wall_problem(row, snapshot)
        if why:
            return *none, why, None
        assert row.price is not None and row.target_level is not None
        first = self._cfg.walls_first_when_full
        if first and not idle:
            return *none, "no free builder", None
        pay, why = self._payer(row.price, snapshot, self._wall_min_fill)
        if pay is None:
            return *none, why, None
        fill = snapshot.resources[pay] / snapshot.storage_caps[pay]  # type: ignore[operator]
        group = -1 if first else len(self._table.groups)
        return (group, row.target_level, -fill, row.price, index), "wall", "", pay

    def wall_rows(
        self, snapshot: MenuSnapshot, *, pay: str | None, min_fill: float
    ) -> list[tuple[int, int]]:
        """(index, level) of every wall row that may be bought now: from ``pay`` at
        ``min_fill`` (None: whatever pays, a wall ring)."""
        found = []
        for index, row in enumerate(snapshot.rows):
            if row.kind != "wall" or self._wall_problem(row, snapshot):
                continue
            assert row.price is not None and row.target_level is not None
            if pay is not None and self._payer(row.price, snapshot, min_fill, pay)[0] is None:
                continue
            found.append((index, row.target_level))
        return found


def too_expensive(snapshot: MenuSnapshot | None, decision: MenuDecision | None) -> dict[str, int]:
    """The cheapest price of each resource among the rows that were too expensive, when
    nothing was chosen (the list is worth reading again once a storage holds it)."""
    cheapest: dict[str, int] = {}
    if snapshot is None or decision is None or decision.index is not None:
        return cheapest
    for index, why in decision.rejected:
        row = snapshot.rows[index]
        if why == "too_expensive" and row.price is not None:
            cheapest[row.resource] = min(row.price, cheapest.get(row.resource, row.price))
    return cheapest
