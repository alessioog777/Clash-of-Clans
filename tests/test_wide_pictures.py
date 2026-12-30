"""Real pictures of a game on a 16:9 screen (27.12.2026): every screen the bot uses there, its
numbers, its buttons and the ground for the troops. A picture is shown by a fake window, and
what is read is the frame the real device makes of it."""

from itertools import chain, repeat
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from conftest import REPO_ROOT
from frames import (
    shipped_classifier,
    shipped_layout,
    shipped_scout_layout,
    shipped_troop_bar_layout,
    template,
)
from wide_game import SMALL, TAKEN, WideGame, best_place, wide_picture

from cocbot import account, battle_result, items_vision, ranked_look, scaled, war_look
from cocbot import night_ground as ng
from cocbot import night_vision as nv
from cocbot import upgrade_dialog_title as title
from cocbot import upgrade_menu_vision as menu
from cocbot import upgrade_vision as uv
from cocbot.army_cookbook import read_tab
from cocbot.battle_layout import load_battle_layout
from cocbot.collect import detect_bubbles
from cocbot.dimming import is_dimmed
from cocbot.geometry import MapPoint, Point, Size
from cocbot.loot import read_loot
from cocbot.night_army import read_army
from cocbot.night_cards import read_cards
from cocbot.night_rows import read_night_page
from cocbot.night_view import find_boat, night_view
from cocbot.troop_bar import read_troop_bar
from cocbot.upgrade_free_grass import free_at
from cocbot.village import read_resources
from cocbot.vision import TEMPLATES_DIR

SIZE = Size(1200, 750)
SIZES = pytest.mark.parametrize("size", [TAKEN, SMALL], ids=str)


@pytest.fixture
def look(window_config):
    def look(name: str, size: Size = TAKEN):
        game = WideGame(window_config, wide_picture(name, size))
        return game, game.device.screenshot()

    return look


# (picture, layout, screen as the classifier names it, whether the game is dimmed)
SCREENS = [
    ("back", "village", "village", False),
    ("storage_tip", "storage_tip", None, False),
    ("treats", "treats", "village", False),
    ("builder_menu", "menu", "builder_menu", False),
    ("sel_bar", "menu", "builder_menu", False),
    ("filter", "menu_filter", None, None),
    ("research_dialog", "window", "upgrade_dialog", None),
    ("attack_menu", "attack_menu", "attack_menu", True),
    ("army", "army", "army_editor", True),
    ("backpack", "backpack", None, True),
    ("item_dialog", "window", None, True),
    ("scout1", "battle", "scout", False),
    ("scout2", "battle", None, False),
    ("run_05", "battle", "battle_active", False),
    ("end_03", "result", "battle_result", True),
    ("night_boat", "night_village", "night_village", False),
    ("night_build", "night_menu", "night_menu", None),
    ("night_menu", "night_start", "night_start_attack", True),
    ("night_army", "night_army", "night_army", True),
    ("night_scout1", "night_battle", "night_scout", None),
    ("night_run_03", "night_battle", "night_battle", None),
    ("night_result", "night_result", "night_result", None),
    ("war_map", "war_map", None, None),
    ("war1", "war_results", None, None),
    ("clouds", "window", None, None),
    ("attacked", "attacked", "attacked", None),
    ("welcome", "welcome", "welcome_back", True),
]


@SIZES
@pytest.mark.parametrize(("name", "layout", "screen", "dim"), SCREENS, ids=lambda v: str(v))
def test_every_screen_is_known(look, name, layout, screen, dim, size):
    game, frame = look(name, size)
    assert game.device.wide and game.layout == layout
    assert frame.shape == (750, 1200, 3)
    if screen is not None:
        assert shipped_classifier().classify(frame).screen.value == screen
    if dim is not None:
        assert is_dimmed(frame) is dim


# -- numbers and names ----------------------------------------------------------------------------


@SIZES
def test_the_village_shows_its_resources_and_bubbles(look, size):
    _, frame = look("back", size)
    layout = shipped_layout()
    have = read_resources(frame, layout.counters)
    assert (have["gold"], have["elixir"], have["dark_elixir"]) == (17869787, 15474035, 470000)
    assert len(detect_bubbles(frame, layout.collect)) >= 9
    assert war_look.war_button(frame) is not None


def test_the_tip_of_a_storage_says_what_it_holds(look):
    _, frame = look("storage_tip")
    assert account.tip_open(frame, "gold")
    assert account.read_capacity(frame, "gold") == 29000000


def test_the_tip_of_a_storage_is_closed_on_grass(look):
    """At ``BESIDE`` stands a building in this village, and the tap would select it."""
    game, frame = look("storage_tip")
    spot = Point(1050, 505)  # what ``free_grass`` finds where no name is covered
    assert free_at(frame, spot)
    pictures = chain([look("back")[1]], repeat(frame))
    phone = SimpleNamespace(screenshot=lambda: next(pictures), tap=game.device.tap)
    game.api.calls.clear()
    account.look_at_storages(
        phone, lambda _frame: True, lambda _frame: {"gold": 5}, lambda _s: None, lambda _f: spot
    )
    downs = [call[2] for call in game.api.calls if call[0] == "mouse_down"]
    # By hand: the open grass right of the village.
    assert len(downs) == 2 and 1310 <= downs[1].x <= 1400 and 570 <= downs[1].y <= 650


@SIZES
def test_the_menu_of_the_builders(look, size):
    _, frame = look("builder_menu", size)
    assert menu.is_builder_menu(frame)
    page = menu.read_page(frame)
    assert page.builders == (1, 6)
    rows = [row for row in page.rows if row.price]
    assert [row.price for row in rows][:4] == [320000, 7600000, 8500000, 160000]
    assert {"royal_champion", "minion_prince"} <= {row.name_id for row in rows}


def test_the_rows_of_the_menu_have_names(look):
    page = menu.read_page(look("builder_menu")[1])
    names = [row.name_id for row in page.rows if row.price]
    assert names[:2] + names[3:4] == ["royal_champion", "grand_warden", "minion_prince"]


def test_the_bar_of_a_building_and_the_dialog(look):
    _, frame = look("sel_bar")
    assert [b for b in uv.find_bar_buttons(frame)]
    _, frame = look("research_dialog")
    known = title.read_title(frame)
    assert known.level == 4
    assert uv.read_white_number(frame, uv.FULL_PRICE_STRIP) == 355000


def test_the_attack_menu_the_army_and_the_bag(look):
    card = ranked_look.ranked_card(look("attack_menu")[1])
    assert (card.used, card.total) == (4, 12)
    assert read_tab(look("army")[1]) == "my_army"
    _, frame = look("backpack")
    assert items_vision.bag_shown(frame)
    assert items_vision.find_slot(frame, "power_potion") is not None
    _, frame = look("item_dialog")
    assert items_vision.dialog_shown(frame)
    assert items_vision.dialog_title(frame) == "power_potion"
    assert len(items_vision.read_bar(look("treats")[1])) == 4


@SIZES
def test_the_enemy_and_the_troops(look, size):
    _, frame = look("scout1", size)
    loot = read_loot(frame, shipped_scout_layout().loot)
    assert (loot.gold, loot.elixir, loot.dark_elixir) == (1041003, 587797, 2237)
    bar = read_troop_bar(frame, shipped_troop_bar_layout())
    assert [(slot.unit, slot.count) for slot in bar.slots] == [
        ("balloon", 2), ("electro_dragon", 11), ("stone_slammer", None), ("minion_prince", None),
        ("dragon_duke", None), ("grand_warden", None), ("royal_champion", None),
        ("rage_spell", 5), ("freeze_spell", 1),
    ]  # fmt: skip


def test_the_troops_during_a_battle_and_the_result(look):
    _, frame = look("run_05")
    bar = read_troop_bar(frame, shipped_troop_bar_layout())
    states = [slot.state.value for slot in bar.slots if slot.state]
    assert states[:2] == ["empty", "empty"] and states.count("deployed") >= 3
    _, frame = look("end_03")
    seen = battle_result.read_battle_result(
        frame, battle_result.load_result_templates(TEMPLATES_DIR)
    )
    assert (seen.stars, seen.percent) == (2, 63)
    assert (seen.gold, seen.elixir, seen.dark_elixir) == (829917, 395819, 1428)


def test_the_night_village_its_menu_and_its_army(look):
    _, frame = look("night_boat")
    have = nv.night_resources(frame)
    assert (have.gold, have.elixir) == (6000000, 6000000)
    assert nv.builders_free(frame) == (0, 2)
    _, frame = look("night_build")
    assert nv.night_resources(frame, panel_open=True).gold == 6000000
    assert len(read_night_page(frame)) >= 8
    _, frame = look("night_menu")
    assert nv.start_window(frame) is not None
    _, frame = look("night_army")
    army = read_army(frame, 6)
    assert army.hero and army.start == ("other", "witch", "giant", "other", "witch", "other")


def test_the_night_battle(look):
    _, frame = look("night_scout1")
    assert nv.battle_phase(frame).value == "night_scout" and len(read_cards(frame)) >= 9
    assert nv.battle_phase(look("night_run_03")[1]).value == "night_battle"
    assert nv.result_screen(look("night_result")[1]).stars == 3


def test_the_maps_of_the_clan_war(look):
    _, frame = look("war_map")
    seen = war_look.war_look(frame)
    assert (seen.screen, seen.phase) == (war_look.WarScreen.MAP_OWN, war_look.WarPhase.ENDED)
    assert war_look.view_map(look("war1")[1]) is not None


# -- a tap lands where the picture shows the button -----------------------------------------------

BUTTONS = [
    ("back", "village/build_hammer.png"),
    ("builder_menu", "menu/close_x.png"),
    ("builder_menu", "menu/filter.png"),
    ("research_dialog", "upgrade/dialog_close_x.png"),
    ("attack_menu", "attack/tab_swords.png"),
    ("army", "attack/army_close_x.png"),
    ("backpack", "items/close_x.png"),
    ("scout1", "attack/next_magnifier.png"),
    ("scout1", "attack/end_battle_en.png"),
    ("run_05", "battle/surrender_en.png"),
    ("end_03", "battle/return_home_en.png"),
    ("night_boat", "night/battle_axes.png"),
    ("night_menu", "night/start_x.png"),
    ("night_army", "night/army_x.png"),
    ("war_map", "war/to_enemy.png"),
    ("war1", "war/view_map.png"),
    ("attacked", "dialog/attacked_home_en.png"),
    ("welcome", "dialog/welcome_okay_en.png"),
]


@SIZES
@pytest.mark.parametrize(("name", "file"), BUTTONS)
def test_a_button_is_tapped_where_the_picture_shows_it(look, name, file, size):
    """Searched for in the whole picture at every scale: this knows nothing of the layouts."""
    game, frame = look(name, size)
    image = template(file)
    score, seen = best_place(frame, image, (1,))
    assert score > 0.75
    unit = size.height / 750
    raw = cv2.resize(game.picture, None, fx=1 / unit, fy=1 / unit, interpolation=cv2.INTER_CUBIC)
    score, (x, y) = best_place(raw, image, np.arange(0.88, 1.14, 0.02))
    assert score > 0.7
    at = game.tapped(Point(round(seen[0]), round(seen[1])))
    assert at is not None
    assert abs(at.x / unit - x) <= 4 and abs(at.y / unit - y) <= 4


def test_the_use_of_every_treat_is_tapped_on_its_own_card(look):
    game, frame = look("treats")
    points = [card.use_point for card in items_vision.read_bar(frame) if card.usable]
    # The middles of the three green cards of the picture, measured by hand.
    for point, middle in zip(points, (965, 1113, 1262), strict=True):
        at = game.tapped(point)
        assert abs(at.x - middle) < 45 and 635 <= at.y <= 665, (point, at)


# -- where the troops go --------------------------------------------------------------------------

# Measured by hand in ``scout2``: the outer walls of the enemy, and everything drawn over the map.
WALLS = np.array([(303, 430), (800, 72), (1290, 440), (830, 790), (770, 790)], np.int32)
DRAWN_OVER = [(10, 10, 270, 215), (1310, 15, 300, 155), (15, 685, 165, 62), (185, 685, 450, 62),
              (1383, 637, 222, 105), (0, 765, 1613, 142), (725, 10, 170, 70)]  # fmt: skip


def _on_a_display(at: Point) -> bool:
    return any(x <= at.x <= x + w and y <= at.y <= y + h for x, y, w, h in DRAWN_OVER)


def test_troops_land_on_free_ground_and_spells_in_the_village(look):
    game, _ = look("scout2")
    battle = load_battle_layout(REPO_ROOT / "config" / "battle.toml", SIZE)
    for edge in battle.deploy.values():
        for point in edge.points:
            at = game.tapped(MapPoint.of(point))
            assert at is not None and not _on_a_display(at)
            outside = -cv2.pointPolygonTest(WALLS, (float(at.x), float(at.y)), True)
            assert 45 < outside < 160, (point, at)
    for point in battle.spells:
        at = game.tapped(MapPoint.of(point))
        assert cv2.pointPolygonTest(WALLS, (float(at.x), float(at.y)), True) > 40


def test_a_map_point_never_presses_a_button_of_the_battle(look):
    game, _ = look("scout2")
    for y in range(0, 750, 30):
        for x in range(0, 1200, 30):
            at = game.tapped(MapPoint(x, y))
            assert at is None or not _on_a_display(at) or at.y > 760, (x, y, at)


# The part of the floor left of the village in ``night_scout1``: beyond it is the forest, where
# the game takes no troops. By hand, clockwise from the left corner.
FLOOR = np.array([(110, 475), (196, 407), (249, 357), (353, 286), (446, 218), (800, 218),
                  (800, 760), (440, 760), (296, 636), (203, 557)], np.int32)  # fmt: skip


@SIZES
def test_the_army_of_the_night_never_goes_into_the_forest(look, size):
    game, frame = look("night_scout1", size)
    points = ng.drop_points(ng.find_outline(frame), 8)
    assert len(set(points)) >= 3
    out = [further for further in map(ng.further_out, points) if further is not None]
    for point in (*points, *out):
        at = game.tapped(MapPoint.of(point))
        at = Point(round(at.x * TAKEN.width / size.width), round(at.y * TAKEN.height / size.height))
        assert cv2.pointPolygonTest(FLOOR, (float(at.x), float(at.y)), True) >= 5, (point, at)


def test_the_floor_of_a_usual_screen_is_judged_as_ever():
    beyond = Point(188, 259)  # above the upper left edge, which only 16:9 has to know
    assert ng.upper_inset(beyond) < 0 and ng.on_floor(beyond)
    with scaled.reading_wide():
        assert not ng.on_floor(beyond)


def test_the_army_of_the_night_lands_beside_the_village(look):
    game, frame = look("night_scout1")
    points = ng.drop_points(ng.find_outline(frame), 8)
    # The red line around the village, by hand; the troop bar and the pills.
    village = np.array([(250, 440), (680, 75), (1120, 420), (690, 760)], np.int32)
    for point in points:
        at = game.tapped(MapPoint.of(point))
        assert at is not None and at.y < 760
        assert not (185 <= at.x <= 635 and 645 <= at.y <= 700)
        assert cv2.pointPolygonTest(village, (float(at.x), float(at.y)), True) < 0


def test_the_boat_of_the_night_is_tapped_on_its_sail(look):
    game, frame = look("night_boat")
    boat = find_boat(frame, night_view(frame))
    at = game.tapped(MapPoint.of(boat))
    assert 1225 <= at.x <= 1350 and 60 <= at.y <= 190


# -- what is never tapped -------------------------------------------------------------------------

# Boxes of the picture, measured by hand: gems, Shop or Free, the row with offers and calendar.
NEVER = {
    "back": [(1375, 170, 230, 100), (1485, 400, 120, 105), (290, 810, 400, 80), (15, 20, 110, 110)],
    "treats": [(1375, 170, 230, 100), (1485, 400, 120, 105), (290, 810, 150, 80)],
    "builder_menu": [(955, 170, 220, 100)],
    "night_boat": [(1375, 122, 225, 42), (1485, 400, 120, 105), (290, 810, 400, 80)],
    "night_scout1": [(15, 640, 165, 62), (185, 650, 420, 48)],
}


@pytest.mark.parametrize("name", NEVER)
def test_a_map_point_never_reaches_gems_offers_or_the_shop(look, name):
    game, _ = look(name)
    for y in range(0, 750, 15):
        for x in range(0, 1200, 15):
            at = game.device._eye.view.target(MapPoint(x, y))
            assert at is None or not any(
                bx <= at.x <= bx + w and by <= at.y <= by + h for bx, by, w, h in NEVER[name]
            ), (x, y, at)


def test_a_window_nobody_has_seen_is_tapped_in_its_middle_only(look):
    """The plain middle: what lies at the edges of a lit village is refused through it too."""
    game, _ = look("item_dialog")
    assert game.tapped(Point(600, 375)) is not None
    for shop in (Point(1180, 375), Point(1180, 660), Point(1180, 180)):
        assert game.tapped(shop) is None
