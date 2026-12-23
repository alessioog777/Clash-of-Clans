"""Walls first when a storage is full, on the captured list (``test_upgrade_priority``):
the wall rows are 15..18 (levels 13, 12, 11, 10 at 750 000, 500 000, 250 000, 100 000)."""

from dataclasses import replace

import pytest
import test_upgrade_priority_th as th
from test_upgrade_priority import DEFAULTS, live, table

from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_priority import KEPT_FOR_WALLS, PriorityChooser, WallPicker

FULL_FILL = 0.9
BRIM = {"gold": 13_000_000, "elixir": 13_500_000, "dark_elixir": 100_000}  # 93 %, 96 %


def chooser(fill=FULL_FILL, pay=("gold", "elixir"), **changes):
    cfg = replace(DEFAULTS, walls_first_when_full=True, **changes)
    return PriorityChooser(table(), cfg, game_caps(), wall_resources=pay, wall_min_fill=fill)


def test_a_full_storage_puts_the_cheapest_wall_before_heroes_and_buildings():
    decision = chooser().choose(live(BRIM))
    assert (decision.index, decision.item) == (18, "wall")
    # The fullest storage pays: elixir (96 %) over gold (93 %).
    assert decision.pay == "elixir"


def test_below_the_fill_the_walls_wait_and_the_buildings_come_first():
    decision = chooser().choose(live())  # 5 M of 14 M
    assert decision.item != "wall"
    assert {dict(decision.rejected)[i] for i in (15, 16, 17, 18)} == {"not_full"}


def test_only_a_full_storage_pays():
    gold_full = {"gold": 13_000_000, "elixir": 1_000_000, "dark_elixir": 100_000}
    decision = chooser().choose(live(gold_full))
    assert (decision.index, decision.pay) == (18, "gold")
    # Elixir walls only: the full gold does not pay them.
    assert chooser(pay=("elixir",)).choose(live(gold_full)).item != "wall"


def test_walls_first_needs_a_free_builder():
    decision = chooser().choose(live(BRIM, builders=(0, 5)))
    assert decision.index is None
    assert dict(decision.rejected)[18] == "no free builder"
    assert chooser().choose(live(BRIM, builders=None)).index is None


def test_a_row_with_the_drop_icon_is_a_wall_paid_by_its_gold_cost():
    snap = live(BRIM)
    rows = list(snap.rows)
    rows[18] = replace(rows[18], resource="elixir")
    decision = chooser().choose(replace(snap, rows=tuple(rows)))
    assert (decision.index, decision.item) == (18, "wall")
    rows[18] = replace(rows[18], resource="dark_elixir")
    rejected = dict(chooser().choose(replace(snap, rows=tuple(rows))).rejected)
    assert rejected[18] == "resource_dark_elixir"


def test_the_wall_rows_of_a_storage_and_of_a_ring():
    picker = chooser()
    assert isinstance(picker, WallPicker) and picker.wall_min_fill == FULL_FILL
    snap = live(BRIM)
    every = [(15, 13), (16, 12), (17, 11), (18, 10)]
    assert picker.wall_rows(snap, pay="elixir", min_fill=0.5) == every
    assert picker.wall_rows(snap, pay="elixir", min_fill=0.97) == []
    # A ring takes no storage.
    poor = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    assert picker.wall_rows(live(poor), pay=None, min_fill=1.0) == every
    # 200 000 elixir pays only the 100 000 row.
    some = {"gold": 0, "elixir": 200_000, "dark_elixir": 0}
    assert picker.wall_rows(live(some), pay="elixir", min_fill=0.0) == [(18, 10)]


def test_walls_at_their_limits_leave_the_full_storage_to_the_buildings():
    # The wall budget of the call is used up: the cheapest wall does not hide the
    # buildings (the flow would end NOTHING_ELIGIBLE on it every menu_retry_s).
    decision = chooser().choose(replace(live(BRIM), walls_allowed=False))
    assert decision.item not in (None, "wall")
    assert {dict(decision.rejected)[i] for i in (15, 16, 17, 18)} == {"wall_limit"}


def test_buildings_at_the_menu_limits_leave_the_call_to_the_walls():
    # menu_walls without walls first: the walls rank after every building, so a call
    # past the menu's purchase limits must drop the buildings to reach a wall.
    cfg = replace(DEFAULTS, menu_walls=True)
    picker = PriorityChooser(
        table(), cfg, game_caps(), wall_resources=("gold", "elixir"), wall_min_fill=FULL_FILL
    )
    assert picker.choose(live(BRIM)).item != "wall"
    decision = picker.choose(replace(live(BRIM), buildings_allowed=False))
    assert (decision.index, decision.item) == (18, "wall")
    rejected = dict(decision.rejected)
    assert rejected[8] == "menu_limit"
    # Nothing at all: no row is chosen.
    nothing = replace(live(BRIM), buildings_allowed=False, walls_allowed=False)
    assert picker.choose(nothing).index is None


# -- one builder for the walls (walls_keep_builder) ----------------------------------------------


def test_the_last_free_builder_is_kept_for_the_walls():
    # Live 22.12.: an archer tower took the last builder, then full storages stopped all.
    keeping = chooser(walls_keep_builder=True)
    decision = keeping.choose(live(builders=(1, 5)))
    assert (decision.index, decision.reason) == (None, KEPT_FOR_WALLS)
    rejected = dict(decision.rejected)
    assert {rejected[i] for i in (15, 16, 17, 18)} == {"not_full"}
    others = {why for i, why in rejected.items() if i not in (15, 16, 17, 18)}
    assert KEPT_FOR_WALLS in others and "too_expensive" not in others
    # A full storage pays a wall with that builder.
    assert keeping.choose(live(BRIM, builders=(1, 5))).item == "wall"


def test_a_second_free_builder_builds_as_before():
    snap = live(builders=(2, 5))
    assert chooser(walls_keep_builder=True).choose(snap) == chooser().choose(snap)
    assert chooser(walls_keep_builder=True).choose(snap).index is not None


def test_no_builder_is_kept_when_it_is_off_or_no_wall_is_left():
    one = live(builders=(1, 5))
    assert chooser().choose(one).item not in (None, "wall")
    # Every wall at the town hall's last level: the list has no wall row.
    done = replace(one, rows=tuple(row for row in one.rows if row.kind != "wall"))
    assert chooser(walls_keep_builder=True).choose(done).index is not None
    # A wall the town hall does not allow keeps none either.
    dear = replace(next(r for r in one.rows if r.kind == "wall"), locked=True)
    locked = replace(done, rows=(*done.rows, dear))
    assert chooser(walls_keep_builder=True).choose(locked).index is not None


def test_a_builder_is_kept_while_the_walls_are_at_their_limits():
    # The hour's walls are bought: the next ones need the builder again.
    snap = replace(live(BRIM, builders=(1, 5)), walls_allowed=False)
    assert chooser(walls_keep_builder=True).choose(snap).reason == KEPT_FOR_WALLS


def test_without_walls_from_the_menu_nothing_is_kept():
    cfg = replace(DEFAULTS, walls_keep_builder=True)
    picker = PriorityChooser(table(), cfg, game_caps())
    assert picker.choose(live(builders=(1, 5))).index is not None


def test_a_free_row_is_placed_with_the_kept_builder():
    # "die free sachen immer direkt holen und plazieren" (22.12.).
    keeping = chooser(walls_keep_builder=True, new_free=True)
    assert keeping.choose(live(builders=(1, 5))).item == "crafting_station"


def test_the_town_hall_waits_for_a_second_builder_too():
    cfg = replace(
        DEFAULTS, walls_first_when_full=True, walls_keep_builder=True, town_hall=True,
        supervised=True, town_hall_max_price=5_000_000,
    )  # fmt: skip
    picker = PriorityChooser(table(), cfg, game_caps(), wall_min_fill=FULL_FILL)
    one = replace(live(builders=(1, 5)), rows=th.ROWS, resources={"gold": 6_000_000})
    assert picker.choose(one).reason == KEPT_FOR_WALLS
    assert picker.choose(replace(one, free_builders=2)).item == "town_hall"


@pytest.mark.parametrize(
    "unread",
    [{"target_level": None}, {"price": None}, {"price": 123}, {"busy": None}, {"locked": None}],
)
def test_a_wall_row_that_is_not_read_keeps_the_builder_too(unread):
    snap = live(builders=(1, 5))
    rows = tuple(replace(row, **unread) if row.kind == "wall" else row for row in snap.rows)
    decision = chooser(walls_keep_builder=True).choose(replace(snap, rows=rows))
    assert decision.reason == KEPT_FOR_WALLS


@pytest.mark.parametrize(
    "ruled_out",
    [
        {"locked": True, "price": None},
        {"busy": True, "price": None},
        {"locked": True, "target_level": None},
        {"target_level": 14, "price": None},
        {"target_level": 14, "price": 123},
        {"target_level": None, "price": 9_999_999},
    ],
)
def test_a_wall_row_that_can_not_be_bought_never_holds_the_builder(ruled_out):
    snap = live(builders=(1, 5))
    rows = tuple(replace(row, **ruled_out) if row.kind == "wall" else row for row in snap.rows)
    decision = chooser(walls_keep_builder=True).choose(replace(snap, rows=rows))
    assert decision.reason != KEPT_FOR_WALLS and decision.index is not None
