"""The priority table, the caps from the game data, the adapter and ``choose`` on the
English list of 18.12. (read by the reader from the committed crops)."""

from dataclasses import replace
from functools import cache
from pathlib import Path

import menu_rig as rig
import pytest

from cocbot.errors import UpgradeConfigError
from cocbot.upgrade_menu_caps import expected_price, game_caps, price_problem
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_listing import union_pages
from cocbot.upgrade_menu_snapshot import MenuSnapshot, event_discount, snapshot
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_priority import PriorityChooser, UpgradeChooser, load_priority, parse_priority

REPO = Path(__file__).resolve().parents[1]
PRIORITY = REPO / "config" / "upgrade_priority.toml"
FIRST_PASS = ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5", "menu_e01_p6")
FULL = {"gold": 5_000_000, "elixir": 5_000_000, "dark_elixir": 100_000}
CAPS = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000}
DEFAULTS = MenuConfig(
    enabled=False,
    decide_only=True,
    priority_file=PRIORITY,
    menu_max_per_hour=3,
    menu_max_total=2,
    menu_retry_s=21600,
    supervised=False,
    heroes=True,
    heroes_max_busy=1,
    new_buildings=False,
    new_free=False,
    menu_walls=False,
    walls_first_when_full=False,
    walls_until_fraction=0.5,
    walls_max_per_call=20,
    walls_max_per_hour=60,
    walls_only=False,
    walls_keep_builder=False,
    use_wall_rings=False,
    walls_select_row=False,
    town_hall=False,
    town_hall_max_price=0,
    reserve_gold=0,
    reserve_elixir=0,
    reserve_dark=0,
)
# (name, kind, count, target level, price, resource) of the 20 rows, in order (18.12.,
# English): the busy Archer Queen on top has no price and no badge.
LIVE = [
    ("Archer Queen", "hero", 1, None, None, "unknown"),
    ("Barbarian King", "hero", 1, 41, 29000, "dark_elixir"),
    ("Squad Barracks", "new", 1, 1, 850000, "elixir"),
    ("Crafting Station", "new", 1, 1, None, "free"),
    ("Minion Prince", "hero", 1, 37, 21000, "dark_elixir"),
    ("Grand Warden", "hero", 1, 34, 3700000, "elixir"),
    ("Archer Tower", "building", 7, 15, 650000, "gold"),
    ("Cannon", "building", 6, 15, 600000, "gold"),
    ("Cannon", "building", 1, 14, 500000, "gold"),
    ("Seeking Air Mine", "building", 6, 3, 600000, "gold"),
    ("Skeleton Trap", "building", 3, 4, 500000, "gold"),
    ("Spring Trap", "building", 8, 6, 500000, "gold"),
    ("Giant Bomb", "building", 6, 4, 375000, "gold"),
    ("Air Bomb", "building", 6, 5, 275000, "gold"),
    ("Bomb", "building", 6, 8, 250000, "gold"),
    ("Wall", "wall", 6, 13, 750000, "gold"),
    ("Wall", "wall", 1, 12, 500000, "gold"),
    ("Wall", "wall", 273, 11, 250000, "gold"),
    ("Wall", "wall", 2, 10, 100000, "gold"),
    ("Town Hall", "town_hall", 1, 13, 4500000, "gold"),
]
# The storages when the captures were taken.
CAPTURED = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 233_900}


@cache
def listing():
    return union_pages([read_page(rig.panel(name)).rows for name in FIRST_PASS])


@cache
def table():
    return load_priority(PRIORITY, game_caps())


def live(resources=None, builders=(4, 5), town_hall_level=12) -> MenuSnapshot:
    return snapshot(
        listing(),
        resources=resources or FULL,
        storage_caps=CAPS,
        builders=builders,
        town_hall_level=town_hall_level,
    )


def choose(snap: MenuSnapshot, **changes):
    chooser: UpgradeChooser = PriorityChooser(table(), replace(DEFAULTS, **changes), game_caps())
    return chooser.choose(snap)


def chosen(snap: MenuSnapshot, **changes):
    decision = choose(snap, **changes)
    return None if decision.index is None else (decision.index, decision.item)


# -- the adapter -------------------------------------------------------------------------


def test_the_live_list_becomes_the_engines_rows():
    snap = live()
    rows = [
        (row.name, row.kind, row.count, row.target_level, row.price, row.resource)
        for row in snap.rows
    ]
    assert rows == LIVE
    assert snap.complete and snap.event_discount == 0.5
    assert (snap.free_builders, snap.total_builders, snap.town_hall_level) == (4, 5, 12)
    assert snap.rows[0].busy is True
    assert all(row.busy is False for row in snap.rows[1:] if row.resource != "free")


def test_the_discount_is_known_only_when_the_rows_agree():
    rows = listing().rows
    assert event_discount(rows) == 0.5
    assert event_discount(tuple(replace(row, sale=False) for row in rows)) == 0.0
    assert event_discount((rows[0], replace(rows[1], sale=False), *rows[2:])) is None
    assert event_discount(()) is None


# -- caps --------------------------------------------------------------------------------


def test_every_live_price_is_exactly_half_the_cost_of_its_level():
    caps = game_caps()
    for row in live().rows[1:]:
        item = caps.resolve(row.name)
        assert item is not None, row.name
        assert price_problem(caps, item, row.target_level, row.price, row.resource, 0.5) == ""


@pytest.mark.parametrize(
    ("item", "level", "price", "resource", "discount", "reason"),
    [
        ("archer_queen", 49, 82000, "dark_elixir", 0.0, ""),
        ("archer_queen", 49, 82000, "dark_elixir", 0.5, "price_not_cap"),
        ("archer_queen", 49, 41000, "dark_elixir", 0.0, "price_not_cap"),
        ("archer_queen", 48, 41000, "dark_elixir", 0.5, "price_not_cap"),
        ("archer_queen", 49, 40000, "dark_elixir", 0.5, "price_not_cap"),
        ("archer_queen", 49, 41000, "elixir", 0.5, "resource_mismatch"),
        ("archer_queen", 49, 41000, "dark_elixir", None, "discount_unknown"),
        ("archer_queen", 49, None, "dark_elixir", 0.5, "no_price"),
        ("archer_queen", 999, 41000, "dark_elixir", 0.5, "no_cap"),
        ("archer_queen", None, 41000, "dark_elixir", 0.5, "no_cap"),
        ("crafting_station", 1, None, "free", 0.5, ""),
        ("squad_barracks", 1, None, "free", 0.5, "free_not_free"),
    ],
)
def test_the_price_must_be_exactly_the_cost_of_the_badge_level(
    item, level, price, resource, discount, reason
):
    assert price_problem(game_caps(), item, level, price, resource, discount) == reason


def test_a_discount_must_give_a_whole_price():
    assert expected_price(1_000, 0.5) == 500
    assert expected_price(1_001, 0.5) is None
    assert expected_price(1_000, None) is None
    assert expected_price(1_000, 1.0) is None


# -- the table ---------------------------------------------------------------------------


def test_the_shipped_table_loads_with_new_and_heroes_first():
    shipped = table()
    assert shipped.groups[:2] == ("new", "heroes")
    assert shipped.rank("new", "squad_barracks") == (0, 0)
    # Its next levels stand with the other buildings of the troops, behind the heroes.
    assert shipped.rank("building", "squad_barracks") > shipped.rank("hero", "dragon_duke")
    assert shipped.rank("hero", "archer_queen") == (1, 0)
    assert shipped.rank("building", "wall") is None


GOOD = {"groups": ["new", "heroes", "defense"], "group": {}}


@pytest.mark.parametrize(
    ("group", "match"),
    [
        ({"new": ["squad_barracks"], "heroes": ["archer_queen"], "defense": ["x"]}, "unknown id"),
        ({"new": ["squad_barracks"], "heroes": ["cannon"], "defense": ["mortar"]}, "heroes"),
        ({"new": ["squad_barracks"], "heroes": ["archer_queen"], "defense": ["wall"]}, "no group"),
        ({"new": ["town_hall"], "heroes": ["archer_queen"], "defense": ["cannon"]}, "no group"),
        ({"new": ["archer_queen"], "heroes": ["archer_queen"], "defense": ["cannon"]}, "heroes"),
        ({"new": ["bomb"], "heroes": ["archer_queen"], "defense": ["cannon", "cannon"]}, "twice"),
        ({"new": [], "heroes": ["archer_queen"], "defense": ["cannon"]}, "non-empty"),
        ({"new": ["bomb"], "heroes": ["archer_queen"]}, "exactly once"),
    ],
)
def test_a_wrong_table_is_refused(group, match):
    with pytest.raises(UpgradeConfigError, match=match):
        parse_priority({**GOOD, "group": group}, game_caps(), PRIORITY)


def test_an_id_in_two_groups_is_refused_except_in_new():
    data = {
        "groups": ["new", "a", "b"],
        "group": {"new": ["cannon"], "a": ["cannon"], "b": ["cannon"]},
    }
    with pytest.raises(UpgradeConfigError, match="'cannon' is in 'a' too"):
        parse_priority(data, game_caps(), PRIORITY)
    data["group"]["b"] = ["mortar"]
    assert parse_priority(data, game_caps(), PRIORITY).rank("building", "cannon") == (1, 0)


def test_an_unreadable_table_is_refused(tmp_path):
    with pytest.raises(UpgradeConfigError, match="cannot be read"):
        load_priority(tmp_path / "missing.toml", game_caps())
    bad = tmp_path / "bad.toml"
    bad.write_text("groups = [", encoding="utf-8")
    with pytest.raises(UpgradeConfigError, match="invalid TOML"):
        load_priority(bad, game_caps())


# -- choose on the live list -------------------------------------------------------------


def test_on_the_captured_list_the_cheaper_cannon_row_is_chosen():
    # 14M gold, 14M elixir, 4/5 builders, the queen busy: no hero (one is busy), no "New"
    # row (off), the first group with a fitting row is defense, and of its two cannon rows
    # (same storage) the cheaper one.
    decision = choose(live(CAPTURED))
    assert (decision.index, decision.item) == (8, "cannon")
    assert decision.reason == "priority defense/cannon"
    rejected = dict(decision.rejected)
    assert [rejected[i] for i in (0, 1, 4, 5)] == ["heroes_busy"] * 4
    assert (rejected[2], rejected[3]) == ("new_off", "free_off")
    assert [rejected[i] for i in (15, 16, 17, 18)] == ["walls_off"] * 4
    assert rejected[19] == "menu_town_hall_disabled"
    assert rejected[7] == "lower priority"
    # Walls allowed as a sink change nothing while a building fits.
    assert chosen(live(CAPTURED), menu_walls=True) == (8, "cannon")


def test_a_second_busy_hero_allowed_makes_the_king_first():
    # The queen is busy (never a candidate), the next hero of the table is the king.
    decision = choose(live(), heroes_max_busy=2)
    assert (decision.index, decision.item) == (1, "barbarian_king")
    assert dict(decision.rejected)[0] == "busy"


def test_with_new_buildings_the_squad_barracks_come_first_and_free_waits():
    decision = choose(live(), new_buildings=True)
    assert (decision.index, decision.item) == (2, "squad_barracks")
    assert (3, "free_off") in decision.rejected
    assert dict(choose(live()).rejected)[2] == "new_off"


def test_without_heroes_the_cheaper_cannon_row_comes_first():
    assert chosen(live(), heroes=False) == (8, "cannon")


def test_too_little_dark_elixir_leaves_the_grand_warden():
    snap = live({**FULL, "dark_elixir": 20_000})
    assert chosen(snap, heroes_max_busy=2) == (5, "grand_warden")
    snap = live({**FULL, "dark_elixir": 29_000})
    assert chosen(snap, heroes_max_busy=2, reserve_dark=1) == (4, "minion_prince")


def test_a_hero_not_known_idle_blocks_every_hero():
    snap = live()
    rows = list(snap.rows)
    rows[1] = replace(rows[1], busy=None)
    decision = choose(replace(snap, rows=tuple(rows)), heroes_max_busy=2)
    assert decision.item == "cannon"
    assert dict(decision.rejected)[4] == "heroes_busy"


def test_a_busy_row_whose_name_is_not_read_counts_as_a_busy_hero():
    snap = live()
    rows = list(snap.rows)
    rows[0] = replace(rows[0], kind="unknown", name="")
    decision = choose(replace(snap, rows=tuple(rows)))
    assert decision.item == "cannon"
    assert dict(decision.rejected)[1] == "heroes_busy"
    assert chosen(replace(snap, rows=tuple(rows)), heroes_max_busy=2) == (1, "barbarian_king")


def test_the_town_hall_is_never_chosen_with_the_defaults():
    rich = {"gold": 10**8, "elixir": 0, "dark_elixir": 0}
    decision = choose(live(rich), heroes=False)
    assert decision.item == "cannon"
    assert dict(decision.rejected)[19] == "menu_town_hall_disabled"


def test_walls_only_with_menu_walls():
    poor = {"gold": 200_000, "elixir": 0, "dark_elixir": 0}
    decision = choose(live(poor))
    assert decision.index is None and decision.reason == "nothing eligible"
    assert dict(decision.rejected)[18] == "walls_off"
    assert chosen(live(poor), menu_walls=True) == (18, "wall")


def test_nothing_is_chosen_on_an_incomplete_list_or_without_a_free_builder():
    assert choose(replace(live(), complete=False)).index is None
    assert choose(live(builders=(0, 5))).reason == "no free builder"
    assert choose(live(builders=None)).reason == "no free builder"


def test_a_wall_needs_no_free_builder():
    # Every builder busy: only a wall may be chosen (a wall takes no builder).
    decision = choose(live(builders=(0, 5)), menu_walls=True)
    assert (decision.index, decision.item) == (18, "wall")
    assert dict(decision.rejected)[0] == "no free builder"
    assert choose(live(builders=None), menu_walls=True).item == "wall"
    poor = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    assert choose(live(poor, builders=(0, 5)), menu_walls=True).reason == "no free builder"


def test_another_town_hall_level_stops_the_menu_path():
    decision = choose(live(town_hall_level=11))
    assert decision.index is None and decision.disable
    assert decision.reason.startswith("menu_th_mismatch")


def test_a_price_that_is_not_the_cap_is_never_chosen():
    snap = live()
    rows = list(snap.rows)
    rows[1] = replace(rows[1], price=28_000)
    decision = choose(replace(snap, rows=tuple(rows)), heroes_max_busy=2)
    assert dict(decision.rejected)[1] == "price_not_cap"
    assert decision.item == "minion_prince"


def test_unknown_storage_or_resource_is_never_chosen():
    snap = live({"gold": None, "elixir": None, "dark_elixir": None})
    decision = choose(snap)
    assert decision.index is None
    assert dict(decision.rejected)[8] == "storage_unknown"
    rows = list(live().rows)
    rows[8] = replace(rows[8], resource="gem")
    assert dict(choose(replace(live(), rows=tuple(rows))).rejected)[8] == "resource_gem"
