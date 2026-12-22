"""Walls from the builder menu, without input: the bar of a wall selected from the menu
(e07), the level of a wall banner, the wall dialog's spec and the choice of the wall row."""

from dataclasses import replace

import frames
import menu_wall_game as wg
import pytest
import upgrade_rig as ur
from test_upgrade_priority import DEFAULTS, live, table

from cocbot import upgrade_menu_wall
from cocbot.geometry import Point
from cocbot.upgrade_dialog import MENU_WALL_SPEC, WALL_SPEC, check_dialog
from cocbot.upgrade_layout import BANNER_BAND
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_points import MENU_HUD_FORBIDDEN
from cocbot.upgrade_menu_tap import check_menu_point
from cocbot.upgrade_menu_wall import banner_level, bar_problem, read_wall_bar, wall_button
from cocbot.upgrade_priority import PriorityChooser

# -- the bar ---------------------------------------------------------------------------


def test_the_bar_of_e07_is_read_whole():
    bar = read_wall_bar(wg.wall_frame())
    assert (bar.banner, bar.level, bar.ring, bar.gem) == (True, 10, True, False)
    assert [(b.centre, b.beige, b.resource, b.price) for b in bar.buttons] == [
        (wg.GOLD_BUTTON, True, "gold", 250_000),
        (wg.ELIXIR_BUTTON, True, "elixir", 250_000),
    ]
    for resource, point in (("gold", wg.GOLD_BUTTON), ("elixir", wg.ELIXIR_BUTTON)):
        assert bar_problem(bar, level=10, resource=resource, price=250_000) == ""
        assert wall_button(wg.wall_frame(), level=10, resource=resource, price=250_000) == point


@pytest.mark.parametrize(
    ("bar", "level", "price", "why"),
    [
        ("e07", 9, 250_000, "banner_level 10 not 9"),
        ("e07", 11, 250_000, "banner_level 10 not 11"),
        ("e07", 10, 100_000, "price 250000 not 100000"),
        ("smudged", 10, 250_000, "price None not 250000"),
        ("other_price", 10, 250_000, "price 550000 not 250000"),
    ],
)
def test_a_bar_that_is_not_the_expected_one_gives_no_button(bar, level, price, why):
    frame = wg.wall_frame(bar=bar)
    assert bar_problem(read_wall_bar(frame), level=level, resource="gold", price=price) == why
    assert wall_button(frame, level=level, resource="gold", price=price) is None


# Price labels of real buttons over a bright map, each unread before 22.12.: the first two
# ended two live calls in a row without a purchase ("price None not 250000").
BRIGHT_LABELS = (250_000, 250_000, 750_000, 250_000, 500_000, 250_000)


@pytest.mark.parametrize(("index", "price"), list(enumerate(BRIGHT_LABELS)))
def test_a_price_over_a_bright_map_is_read(index, price):
    height = upgrade_menu_wall.PRICE_LABEL.h
    labels = frames.data("menu/walls/price_labels.png")
    assert labels.shape[0] == height * len(BRIGHT_LABELS)
    assert upgrade_menu_wall._price(labels[index * height : (index + 1) * height]) == price


@pytest.mark.parametrize(
    ("reads", "price"),
    [
        ((None, 250_000, None), 250_000),
        ((250_000, 250_000, 250_000), 250_000),
        ((250_000, None, 260_000), None),
        ((None, None, None), None),
    ],
)
def test_scales_that_disagree_read_no_price(monkeypatch, reads, price):
    by_scale = dict(zip(upgrade_menu_wall.PRICE_SCALES, reads, strict=True))
    monkeypatch.setattr(
        upgrade_menu_wall, "_number", lambda image, scale, *, banner: by_scale[scale]
    )
    label = frames.data("menu/walls/price_labels.png")[: upgrade_menu_wall.PRICE_LABEL.h]
    assert upgrade_menu_wall._price(label) == price


def test_without_a_selected_wall_there_is_no_bar():
    bar = read_wall_bar(wg.mf.menu_frame("menu_e01_p5"))
    assert (bar.banner, bar.level, bar.buttons, bar.ring) == (False, None, (), False)
    assert bar_problem(bar, level=10, resource="gold", price=250_000) == "no_banner"


@pytest.mark.parametrize("panel", ["menu_e07_wall_sel", "menu_e09_wall_sel", "menu_e11_top2"])
def test_the_level_of_recorded_wall_banners_is_read(panel):
    # e07, e09 and e11 keep the wall of the "Wall x 273" row selected: "Wall (Level 10)".
    frame = wg.wall_frame(panel)
    assert banner_level(frame) == (True, 10)
    # The menu's banner lies above the band searched on the village.
    assert banner_level(frame, BANNER_BAND) == (False, None)


def test_the_hero_halls_bar_gives_no_wall_button():
    # e06: "Hero Hall (Level 6)" with "Boost Heroes" and "Boost Builders" (blue) over
    # WALL_BAR_BAND; its upgrade button pays elixir. Nothing of it is a wall's bar.
    frame = wg.mf.menu_frame("menu_e06_hero_hall")
    frames.put(frame, frames.data("menu/hero_hall_bar_e06.png"), wg.BAR_AT)
    bar = read_wall_bar(frame)
    assert (bar.banner, bar.level) == (False, None)
    for resource in ("gold", "elixir"):
        assert bar_problem(bar, level=10, resource=resource, price=250_000) == "no_banner"
        assert wall_button(frame, level=10, resource=resource, price=250_000) is None
        assert wall_button(frame, level=6, resource=resource, price=4_250_000) is None


def test_only_the_beige_buttons_may_be_tapped_on_the_bar():
    for point in (wg.GOLD_BUTTON, wg.ELIXIR_BUTTON):
        assert check_menu_point("wall_bar", point) == point
    forbidden = {
        "ring": wg.RING,
        "info": Point(292, 575),
        "row": Point(400, 575),
        "more": Point(505, 575),
    }
    for point in forbidden.values():
        with pytest.raises(Exception, match="wall_bar"):
            check_menu_point("wall_bar", point)
    ring = MENU_HUD_FORBIDDEN["wall_ring"]
    assert ring.x <= wg.RING.x < ring.x + ring.w


# -- the wall dialog -------------------------------------------------------------------


def wall_verdict(frame, **kw):
    args = {"resource": "gold", "storage": 10**7, "level": 11, "list_price": 250_000}
    return check_dialog(frame, MENU_WALL_SPEC, **{**args, "cost_cap": 250_000, **kw})


def test_the_wall_dialog_must_name_the_badge_and_the_list_price():
    assert wall_verdict(ur.dialog()).ok and wall_verdict(ur.dialog()).price == 250_000
    assert wall_verdict(ur.dialog(), level=12).reason == "level"
    assert wall_verdict(ur.dialog(), level=None).reason == "level"
    assert wall_verdict(ur.dialog(), list_price=500_000).reason == "price_mismatch"
    assert wall_verdict(ur.dialog(), cost_cap=200_000).reason == "price_over_cap"
    assert wall_verdict(ur.dialog(), storage=100_000).reason == "price_over_storage"
    assert wall_verdict(ur.dialog(), resource="elixir").reason == "confirm_icon"
    assert wall_verdict(ur.dialog(lower="dialog_lower_e03")).reason == "time"
    # The wall path's own spec is unchanged: no level, no list price.
    assert check_dialog(ur.dialog(), WALL_SPEC, resource="gold", storage=10**7, cost_cap=10**6).ok


# -- the choice ------------------------------------------------------------------------


def wall_choice(resources, **kw):
    cfg = replace(DEFAULTS, menu_walls=True, heroes=False)
    options = {"wall_resources": ("gold", "elixir"), **kw}
    return PriorityChooser(table(), cfg, game_caps(), **options).choose(live(resources))


def test_the_lowest_wall_level_that_fits_is_chosen_after_everything_else():
    decision = wall_choice({"gold": 200_000, "elixir": 0, "dark_elixir": 0})
    assert (decision.index, decision.item, decision.pay) == (18, "wall", "gold")
    assert decision.reason == "priority walls/wall"
    # Rich enough for a building: the building comes first, the walls wait.
    assert wall_choice({"gold": 5_000_000, "elixir": 0, "dark_elixir": 0}).item != "wall"


def test_the_fullest_allowed_storage_pays_the_wall():
    poor = {"gold": 200_000, "elixir": 13_000_000, "dark_elixir": 0}
    assert wall_choice(poor).pay == "elixir"
    assert wall_choice(poor, wall_resources=("gold",)).pay == "gold"
    # Elixir alone, but under the fill the wall path asks for: no wall.
    decision = wall_choice({"gold": 0, "elixir": 1_000_000, "dark_elixir": 0}, wall_min_fill=0.9)
    assert decision.index is None and dict(decision.rejected)[18] == "not_full"


def test_a_wall_row_whose_price_is_not_its_level_or_above_the_town_hall_is_refused():
    snap = live({"gold": 200_000, "elixir": 0, "dark_elixir": 0})
    rows = list(snap.rows)
    rows[18] = replace(rows[18], price=150_000)
    cfg = replace(DEFAULTS, menu_walls=True, heroes=False)
    chooser = PriorityChooser(table(), cfg, game_caps())
    decision = chooser.choose(replace(snap, rows=tuple(rows)))
    assert decision.index is None and dict(decision.rejected)[18] == "price_not_cap"
    # Without the town hall row, a town hall 8 allows no wall level 10.
    low = chooser.choose(replace(snap, rows=snap.rows[:19], town_hall_level=8))
    assert dict(low.rejected)[18] == "wall_over_town_hall"
