"""The town hall rule: bought only when nothing but walls and busy buildings is left, and
each of its conditions alone blocks it."""

from dataclasses import replace

import pytest
from test_upgrade_priority import DEFAULTS, PRIORITY

from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_snapshot import MenuRow, MenuSnapshot
from cocbot.upgrade_priority import PriorityChooser, load_priority
from cocbot.upgrade_priority_th import town_hall_problem

READY = replace(DEFAULTS, town_hall=True, supervised=True, town_hall_max_price=5_000_000)
HALL = MenuRow("Town Hall", "town_hall", 1, 13, 4_500_000, "gold", False, False)
WALL = MenuRow("Wall", "wall", 278, 11, 250_000, "gold", False, False)
BUSY = MenuRow("Cannon", "building", 6, 15, 600_000, "gold", True, True)
ROWS = (BUSY, WALL, HALL)


def snap(rows=ROWS, **changes) -> MenuSnapshot:
    base = MenuSnapshot(
        rows=rows,
        complete=True,
        resources={"gold": 6_000_000, "elixir": 0, "dark_elixir": 0},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=1,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.5,
    )
    return replace(base, **changes)


def problem(s: MenuSnapshot, cfg=READY) -> str:
    index = next(i for i, row in enumerate(s.rows) if row.kind == "town_hall")
    return town_hall_problem(s, index, cfg, game_caps())


def test_the_town_hall_is_bought_when_only_walls_and_busy_buildings_are_left():
    assert problem(snap()) == ""
    chooser = PriorityChooser(load_priority(PRIORITY, game_caps()), READY, game_caps())
    decision = chooser.choose(snap())
    assert (decision.index, decision.item) == (2, "town_hall")
    # Before the walls, even when walls may be bought from the menu.
    chooser = PriorityChooser(
        load_priority(PRIORITY, game_caps()), replace(READY, menu_walls=True), game_caps()
    )
    assert chooser.choose(snap()).item == "town_hall"
    # Past the menu's purchase limits the town hall is no wall: a wall call skips it.
    decision = chooser.choose(snap(buildings_allowed=False))
    assert decision.item == "wall" and dict(decision.rejected)[2] == "menu_limit"


@pytest.mark.parametrize(
    ("row", "by"),
    [
        (MenuRow("Archer Queen", "hero", 1, 49, 41000, "dark_elixir", True, True), "Arc"),
        (MenuRow("Squad Barracks", "new", 1, 1, 850000, "elixir", False, False), "Squad"),
        (MenuRow("", "unknown", None, None, None, "unknown", None, None), "unknown"),
        (replace(BUSY, busy=None), "Cannon"),
        (replace(BUSY, busy=False), "Cannon"),
    ],
)
def test_anything_but_a_wall_or_a_busy_building_blocks_it(row, by):
    assert problem(snap((row, *ROWS))).startswith(f"menu_town_hall_blocked by={by}")


@pytest.mark.parametrize(
    ("cfg", "changes", "hall", "reason"),
    [
        (replace(READY, town_hall=False), {}, {}, "menu_town_hall_disabled"),
        (READY, {"complete": False}, {}, "the list was not read to its end"),
        (READY, {}, {"target_level": None}, "the town hall level was not read"),
        (READY, {"town_hall_level": 11}, {}, "menu_th_mismatch"),
        (READY, {"free_builders": 0}, {}, "no free builder"),
        (READY, {"free_builders": None}, {}, "no free builder"),
        (READY, {}, {"busy": None}, "busy"),
        (READY, {}, {"resource": "elixir"}, "resource_elixir"),
        (READY, {}, {"price": 4_000_000}, "price_not_cap"),
        (READY, {"event_discount": 0.0}, {}, "price_not_cap"),
        (READY, {"event_discount": None}, {}, "discount_unknown"),
        (replace(READY, town_hall_max_price=4_499_999), {}, {}, "over town_hall_max_price"),
        (READY, {"resources": {"gold": None}}, {}, "storage_unknown"),
        (READY, {"resources": {"gold": 4_499_999}}, {}, "too_expensive"),
        (replace(READY, reserve_gold=1_500_001), {}, {}, "too_expensive"),
    ],
)
def test_each_condition_alone_blocks_it(cfg, changes, hall, reason):
    rows = (BUSY, WALL, replace(HALL, **hall))
    assert problem(snap(rows, **changes), cfg) == reason


def test_a_town_hall_level_other_than_the_next_disables_the_menu_path():
    chooser = PriorityChooser(load_priority(PRIORITY, game_caps()), DEFAULTS, game_caps())
    decision = chooser.choose(snap(town_hall_level=13))
    assert decision.disable and decision.index is None
