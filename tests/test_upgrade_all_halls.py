"""Upgrades of every town hall: the windows, prices and rows of a town hall 19 account
(25.12.), where nothing was on sale.

``titles_th19`` holds the title lines of 44 windows (42 px each, at y 30, x 235 of the
frame, 48 colours), in the order of ``TITLES``, then ``OTHER``. ``prices_th19``: the confirm
button's middle (56 px each, at 764, 636), in the order of ``PRICES``.
``dialog_lower_full_champion``: the lower part of the Royal Champion's dialog."""

from dataclasses import replace
from pathlib import Path

import menu_rig
import numpy as np
import pytest
import upgrade_rig as rig
from frames import data, put
from test_upgrade_priority import CAPS, DEFAULTS, FULL

from cocbot.geometry import Point
from cocbot.glyphs import read_green_number, read_white_number
from cocbot.upgrade_dialog import HERO_IDS, HERO_SPEC, MENU_SPEC, WALL_SPEC, check_dialog
from cocbot.upgrade_dialog_refused import MAX_DIALOG_MISSES
from cocbot.upgrade_dialog_title import (
    TEMPLATES_DIR,
    _name_ids,
    name_score,
    read_title,
    title_known,
    title_scale,
)
from cocbot.upgrade_layout import FULL_PRICE_STRIP, PRICE_STRIP
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_names import KIND_OF, NAMES
from cocbot.upgrade_menu_snapshot import MenuRow, MenuSnapshot, plan_row
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_priority import PriorityChooser, load_priority

REPO = Path(__file__).resolve().parents[1]
# The window's name -> its level, price and resource, read by eye.
TITLES = {
    "air_bomb": (12, 6_500_000, "gold"),
    "air_defense": (16, 18_500_000, "gold"),
    "army_camp": (14, 24_000_000, "elixir"),
    "blacksmith": (11, 31_000_000, "elixir"),
    "bomb": (13, 6_500_000, "gold"),
    "bomb_tower": (13, 16_500_000, "gold"),
    "builder_hut": (8, 20_000_000, "gold"),
    "clan_castle": (15, 31_500_000, "elixir"),
    "dark_elixir_drill": (12, 12_500_000, "elixir"),
    "dark_elixir_storage": (13, 20_000_000, "elixir"),
    "dragon_duke": (9, 120_000, "dark_elixir"),
    "elixir_collector": (18, 8_500_000, "gold"),
    "elixir_storage": (19, 12_500_000, "gold"),
    "firespitter": (3, 22_500_000, "gold"),
    "giant_bomb": (11, 7_000_000, "gold"),
    "giga_bomb": (4, 14_000_000, "gold"),
    "gold_mine": (18, 8_500_000, "elixir"),
    "gold_storage": (19, 12_500_000, "elixir"),
    "grand_warden": (36, 7_600_000, "elixir"),
    "hero_hall": (12, 23_500_000, "elixir"),
    "hidden_tesla": (17, 16_500_000, "gold"),
    "laboratory": (17, 30_500_000, "elixir"),
    "logger": (2, 18_000_000, "elixir"),
    "longshot": (3, 22_000_000, "elixir"),
    "minion_prince": (63, 160_000, "dark_elixir"),
    "mortar": (18, 15_500_000, "gold"),
    "multi_archer_tower": (4, 23_000_000, "gold"),
    "multi_gear_tower": (3, 23_500_000, "gold"),
    "pet_house": (12, 23_000_000, "elixir"),
    "ricochet_cannon": (4, 22_000_000, "gold"),
    "royal_champion": (45, 320_000, "dark_elixir"),
    "scattershot": (7, 19_500_000, "gold"),
    "seeking_air_mine": (7, 7_500_000, "gold"),
    "skeleton_trap": (5, 10_500_000, "gold"),
    "smasher": (2, 13_000_000, "elixir"),
    "spell_factory": (10, 18_500_000, "elixir"),
    # "Upgrade Rage Spell Tower to Level 4?"
    "spell_tower": (4, 17_000_000, "gold"),
    "spring_trap": (7, 1_700_000, "gold"),
    "squad_barracks": (2, 3_000_000, "elixir"),
    "super_wizard_tower": (2, 25_500_000, "gold"),
    "wizard_tower": (9, 1_300_000, "gold"),
    "x_bow": (13, 18_500_000, "gold"),
}
# "Firecracker Tower (Locked)", "Supercharge Monolith to Charge 1?".
OTHER = ("firecracker_tower", "monolith")
# White ones (Royal Champion, Dragon Duke, Minion Prince, Monolith) and two red ones.
PRICES = (320_000, 120_000, 160_000, 220_000, None, None)
GUARDIANS = {"longshot", "logger", "smasher"}


def window(name: str, lower: str = "dialog_lower_full_champion"):
    """The frame of the window ``name``: its title over the Royal Champion's lower part."""
    index = [*TITLES, *OTHER].index(name)
    frame = rig.dialog(lower=lower)
    frame[28:78, 60:1080] = 60
    line = data("upgrade/titles_th19.png")[42 * index : 42 * (index + 1)]
    put(frame, line, Point(235, 30))
    return frame


def check(name: str, frame, **kwargs):
    level, _, _ = TITLES.get(name, (1, 0, ""))
    args = dict(
        resource="dark_elixir",
        storage=400_000,
        name_id=name,
        level=level,
        list_price=320_000,
        sale=False,
    )
    spec = HERO_SPEC if name in HERO_IDS else MENU_SPEC
    return check_dialog(frame, spec, **{**args, **kwargs})


# -- the titles --------------------------------------------------------------------------


@pytest.mark.parametrize("name", TITLES)
def test_every_title_is_its_own_name_and_no_other(name):
    title = read_title(window(name))
    # "3?" of the Longshot: the question mark starts one column behind the digit.
    assert (title.level, title.reason) == (TITLES[name][0], "")
    assert name_score(title, name) >= 0.95
    others = [i for i in _name_ids(str(TEMPLATES_DIR / "menu")) if i != name]
    assert len(others) >= len(TITLES) - 1
    assert all(name_score(title, other) == 0.0 for other in others)


@pytest.mark.parametrize("name", OTHER)
def test_a_supercharge_or_a_locked_building_is_no_upgrade(name):
    frame = window(name)
    assert read_title(frame).reason and read_title(frame).level is None
    # Neither as itself nor as any building whose title is known.
    for name_id in (name, *TITLES):
        if name_id not in HERO_IDS:
            assert check(name_id, frame, level=1).reason == "title", name_id


def test_one_column_of_the_word_level_is_no_other_size():
    assert [title_scale(width) for width in (86, 87, 88)] == [1.0, 1.0, 1.0]
    assert title_scale(80) == 80 / 87


# -- the price without a sale ------------------------------------------------------------


@pytest.mark.parametrize("index", range(len(PRICES)))
def test_the_white_price_is_read_and_a_red_one_is_not(index):
    frame = np.zeros((750, 1200, 3), np.uint8)
    put(frame, data("upgrade/prices_th19.png")[56 * index : 56 * (index + 1)], Point(764, 636))
    assert read_white_number(frame, FULL_PRICE_STRIP) == PRICES[index]
    assert read_green_number(frame, PRICE_STRIP) is None


@pytest.mark.parametrize("lower", ["e03", "e05", "e08", "d_prince", "d_warden", "d_cannon14"])
def test_the_crossed_out_price_of_a_sale_is_never_read(lower):
    frame = rig.dialog(lower=f"dialog_lower_{lower}")
    assert read_white_number(frame, FULL_PRICE_STRIP) is None
    assert read_green_number(frame, PRICE_STRIP) is not None


def test_a_hero_dialog_without_a_sale_passes():
    frame = window("royal_champion")
    verdict = check("royal_champion", frame)
    assert (verdict.ok, verdict.price) == (True, 320_000)
    for wrong, reason in [
        ({"sale": True}, "sale"),
        ({"list_price": 160_000}, "price_mismatch"),
        ({"storage": 319_999}, "price_over_storage"),
        ({"level": 44}, "level"),
        ({"resource": "elixir"}, "resource"),
        ({"name_id": "dragon_duke"}, "title"),
    ]:
        assert check("royal_champion", frame, **wrong).reason == reason


def test_a_sale_row_and_a_row_without_a_sale_never_take_the_others_dialog():
    frame = rig.dialog(lower="dialog_lower_d_prince", title="title_d_prince")
    args = dict(resource="dark_elixir", storage=400_000, name_id="minion_prince", level=37)
    assert check_dialog(frame, HERO_SPEC, list_price=21_000, sale=True, **args).ok
    for price in (21_000, 42_000):
        verdict = check_dialog(frame, HERO_SPEC, list_price=price, sale=False, **args)
        assert verdict.reason == "sale"


def test_a_wall_still_has_a_cap_without_a_sale():
    frame = window("royal_champion")
    verdict = check_dialog(frame, WALL_SPEC, resource="gold", storage=10**8, cost_cap=10**7)
    assert verdict.reason == "title"


# -- the list ----------------------------------------------------------------------------


def rows(page: str):
    return {
        row.name_id: row for row in read_page(menu_rig.panel(page)).rows if row.name_id is not None
    }


def test_a_red_price_is_read_and_the_row_is_idle():
    first, second, third = (rows(f"menu_th19_p{n}") for n in (1, 2, 3))
    assert {name: row.price for name, row in first.items() if name != "wall"} == {
        "spiky_tower": 500_000,
        "hero_hall": 23_500_000,
        "pet_house": 23_000_000,
        "grand_warden": 7_600_000,
        "spell_factory": 18_500_000,
        "army_camp": 24_000_000,
    }
    assert second["clan_castle"].price == 31_500_000
    assert second["air_bomb"].price == 1_200_000  # white
    assert third["builder_hut"].price == 20_000_000
    # A hero that is too expensive is not taken for a busy one.
    assert first["grand_warden"].busy is False


def test_the_game_data_has_the_level_and_price_of_every_row_and_window():
    caps = game_caps()
    for name, (level, price, resource) in TITLES.items():
        item = caps.resolve(NAMES[name][0])
        if name in GUARDIANS:
            assert item is None
        else:
            assert item == name and caps.cost(item, level) == (price, resource), name


# -- the choice --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def table():
    return load_priority(REPO / "config" / "upgrade_priority.toml", game_caps())


def test_every_name_of_the_menu_has_a_place_in_the_priority(table):
    # Walls have rules of their own, the Crafting Station is only taken for FREE, and the
    # game data has no prices for the guardians.
    without = {name for name, kind in KIND_OF.items() if table.rank(kind.value, name) is None}
    assert without == {"wall", "crafting_station"} | GUARDIANS
    assert table.rank("new", "squad_barracks") and table.rank("building", "squad_barracks")


def chooser(table, **kwargs):
    return PriorityChooser(
        table, replace(DEFAULTS, **kwargs), game_caps(), dialog_known=title_known
    )


def snap(*rows, **kwargs) -> MenuSnapshot:
    args = dict(
        complete=True,
        resources={**FULL, "gold": 29_000_000, "elixir": 29_000_000},
        storage_caps={**CAPS, "gold": 29_000_000, "elixir": 29_000_000},
        free_builders=1,
        total_builders=6,
        town_hall_level=19,
        event_discount=0.0,
    )
    return MenuSnapshot(rows=tuple(rows), **{**args, **kwargs})


def row(name: str, level: int, price: int, resource: str = "gold") -> MenuRow:
    kind = "hero" if name in HERO_IDS else "building"
    return MenuRow(NAMES[name][0], kind, 1, level, price, resource, False, False)


def test_a_hero_too_expensive_does_not_hold_back_the_others(table):
    warden = plan_row(rows("menu_th19_p1")["grand_warden"])
    champion = row("royal_champion", 45, 320_000, "dark_elixir")
    poor = {"gold": 0, "elixir": 1_000_000, "dark_elixir": 400_000}
    decision = chooser(table).choose(snap(warden, champion, resources=poor))
    assert decision.item == "royal_champion"
    assert decision.rejected == ((0, "too_expensive"),)


@pytest.mark.parametrize("name", ["monolith", "inferno_tower", "revenge_tower"])
def test_a_building_without_a_known_title_is_not_chosen(table, name):
    caps = game_caps()
    cost, resource = caps.cost(name, 2)
    full = {"gold": 10**8, "elixir": 10**8, "dark_elixir": 10**8}
    found = chooser(table).choose(snap(row(name, 2, cost, resource), resources=full))
    assert (found.index, found.rejected) == (None, ((0, "no_dialog_title"),))


def test_a_row_whose_dialog_failed_twice_leaves_the_list_to_the_others(table):
    choose = chooser(table)
    shot = snap(row("spell_tower", 4, 17_000_000), row("mortar", 18, 15_500_000))
    for _ in range(MAX_DIALOG_MISSES):
        assert choose.choose(shot).item == "spell_tower"
        choose.refuse_row("spell_tower", 4)
    decision = choose.choose(shot)
    assert (decision.item, decision.rejected) == ("mortar", ((0, "dialog_refused"),))
    # The same building at another level is another row.
    assert choose.choose(snap(row("spell_tower", 3, 14_000_000))).rejected != (
        (0, "dialog_refused"),
    )
