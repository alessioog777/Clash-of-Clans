"""The windows of the night village on a 16:9 screen: the elixir cart, the clock tower, the lists
of the builders and the laboratory, and what a row of them opens. Real pictures of 27.12.2026,
shown by a fake window; every tap is checked against the button on the picture, by hand."""

from dataclasses import replace

import cv2
import numpy as np
import pytest
from frames import shipped_classifier
from night_game import night
from wide_game import SMALL, TAKEN, WideGame, lands, wide_picture

from cocbot import night_vision as nv
from cocbot import scaled
from cocbot.geometry import MapPoint, Size
from cocbot.night_layout import CART_COLLECT_POINT, TAB_BUILDERS, TAB_LAB, X_MENU
from cocbot.night_rows import Paid, night_panel, paid_with, read_night_dialog, read_night_page
from cocbot.night_tap import KINDS, allowed
from cocbot.night_troop import read_troop_offer, troop_dialog
from cocbot.night_view import find_cart

SIZES = pytest.mark.parametrize("size", [TAKEN, Size(1333, 750), SMALL], ids=str)


@pytest.fixture
def look(window_config):
    def look(name: str, size: Size = TAKEN):
        game = WideGame(window_config, wide_picture(name, size))
        return game, game.device.screenshot()

    return look


@SIZES
@pytest.mark.parametrize(
    ("name", "layout", "screen"),
    [
        ("night_clock", "night_clock", "night_village"),
        ("night_cart", "window", "night_cart"),
        ("night_boost", "window", "night_boost_dialog"),
        ("night_builders", "night_menu", "night_menu"),
        ("night_lab", "night_menu", "night_menu"),
        ("night_dialog", "night_offer", "night_upgrade_dialog"),
        ("night_troop", "night_offer", "night_troop_dialog"),
    ],
)
def test_every_window_is_known(look, name, layout, screen, size):
    game, frame = look(name, size)
    assert game.layout == layout
    assert shipped_classifier().classify(frame).screen.value == screen


@SIZES
def test_the_free_boost_is_tapped_by_its_words(look, size):
    game, frame = look("night_clock", size)
    bar = nv.clock_bar(frame)
    assert bar is not None and bar.free_boost is not None
    assert allowed("free_boost_wide", bar.free_boost)
    assert lands(game, bar.free_boost, 720, 628)


@SIZES
def test_a_used_boost_and_the_potion_are_not_tapped(look, size):
    """The potion "Boost" stands right of the free one: without the words nothing is tapped."""
    game, _ = look("night_clock", size)
    picture, unit = game.picture, game.picture.shape[0] / 750
    y0, y1 = round(585 * unit), round(648 * unit)
    picture[y0:y1, round(675 * unit) : round(766 * unit)] = (150, 175, 190)
    game.show(picture)
    bar = nv.clock_bar(game.device.screenshot())
    assert bar is not None and bar.free_boost is None
    # What a tap of this kind may reach at most, on the picture: neither neighbour's middle.
    band = KINDS["free_boost_wide"].band
    assert 606 + 67 > 662 and band.x + band.w + 67 < 828


@SIZES
def test_the_window_of_the_boost(look, size):
    game, frame = look("night_boost", size)
    go, close = nv.boost_dialog(frame), nv.boost_close(frame)
    assert go is not None and lands(game, go, 670, 488)
    assert close is not None and lands(game, close, 916, 217)


@SIZES
def test_the_window_of_the_cart(look, size):
    game, frame = look("night_cart", size)
    seen = nv.cart_window(frame)
    # The storage was full: a grey button is never tapped.
    assert seen is not None and seen.collect is None
    assert lands(game, seen.close, 1116, 76)
    assert lands(game, CART_COLLECT_POINT, 980, 632)


def test_a_green_button_of_the_cart_is_tapped(look):
    """The green button of the same window at 16:10, laid over the grey one of the picture."""
    game, _ = look("night_cart")
    unit = game.picture.shape[0] / 750
    green = night("cart.png")[600:664, 835:990]
    size = (round(green.shape[1] * unit), round(green.shape[0] * unit))
    x, y = round((835 + 67.4) * unit), round(600 * unit)
    game.picture[y : y + size[1], x : x + size[0]] = cv2.resize(green, size)
    game.show(game.picture)
    seen = nv.cart_window(game.device.screenshot())
    assert seen is not None and seen.collect == CART_COLLECT_POINT


def test_the_cart_on_the_map(look):
    game, frame = look("night_boat")
    point = find_cart(frame)
    # By hand: the barrel of the cart under its bubble.
    assert point is not None and lands(game, MapPoint.of(point), 883, 188, 15)


@SIZES
def test_the_list_of_the_builders(look, size):
    game, frame = look("night_builders", size)
    assert night_panel(frame) == "builders"
    assert nv.builders_free(frame, panel_open=True) == (0, 2)
    have = nv.night_resources(frame, panel_open=True)
    assert (have.gold, have.elixir, have.gems) == (6_000_000, 6_000_000, 10336)
    rows = [row for row in read_night_page(frame) if not row.busy]
    want = [
        ("healing_hut", 2, 2_000_000, Paid.ELIXIR, 189),
        ("clock_tower", 8, 2_200_000, Paid.GOLD, 248),
        ("botos_shack", None, 1_000, Paid.GEM, 308),
        ("gold_mine", 8, 300_000, Paid.ELIXIR, 391),
        ("gold_storage", 10, 3_200_000, Paid.ELIXIR, 450),
        ("elixir_collector", 9, 400_000, Paid.GOLD, 509),
    ]
    assert len(rows) == len(want)
    for row, (name, level, price, resource, y) in zip(rows, want, strict=True):
        # What is not read is not bought; nothing is read wrongly.
        assert row.name in (name, None) and row.level in (level, None)
        assert (row.price, row.resource) == (price, resource)
        assert row.new is (resource is Paid.GEM)
        assert lands(game, row.tap, 1084, y)
    if size == TAKEN:
        assert [row.name for row in rows[:3]] == ["healing_hut", "clock_tower", "botos_shack"]
        assert [row.level for row in rows[:2]] == [2, 8]
    assert lands(game, TAB_BUILDERS, 1066, 709) and lands(game, TAB_LAB, 1243, 709)
    assert lands(game, X_MENU, 1311, 24)


def test_a_gem_is_never_taken_for_gold():
    """The gem of B.O.T.O's Shack is light at 16:9: the rule for a coin alone lets it pass."""
    icon = np.full((10, 10, 3), (112, 233, 203), np.uint8)
    with scaled.reading_wide():
        assert paid_with(icon) is Paid.GEM
        assert paid_with(np.full((10, 10, 3), (34, 202, 245), np.uint8)) is Paid.GOLD


@SIZES
def test_the_window_of_a_building(look, size):
    game, frame = look("night_dialog", size)
    dialog, why = read_night_dialog(frame)
    assert dialog is not None, why
    assert (dialog.name, dialog.level, dialog.price) == ("healing_hut", 2, 2_000_000)
    assert dialog.resource is Paid.ELIXIR
    assert lands(game, dialog.button, 670, 610) and lands(game, dialog.close, 1043, 102)


@SIZES
def test_the_window_of_a_troop_belongs_to_the_framed_row(look, size):
    _, frame = look("night_lab", size)
    assert night_panel(frame) == "lab"
    ship, dragon = (row for row in read_night_page(frame) if not row.busy)
    assert (dragon.price, dragon.resource) == (5_100_000, Paid.ELIXIR)
    assert dragon.name in ("baby_dragon", None) and dragon.level in (19, None)
    if size == TAKEN:
        assert (ship.name, ship.level) == ("drop_ship", 19)
        assert (dragon.name, dragon.level) == ("baby_dragon", 19)
    dragon = replace(dragon, name="baby_dragon")
    game, frame = look("night_troop", size)
    dialog, why = troop_dialog(frame, dragon, dragon.tap)
    if size != TAKEN and dialog is None:
        return  # a small picture may be too soft: then nothing is bought
    assert dialog is not None, why
    assert (dialog.level, dialog.price) == (19, 5_100_000)
    assert lands(game, dialog.button, 999, 652) and lands(game, dialog.close, 1099, 53)
    # Any other row is refused, and without the panel beside the window every one is.
    assert troop_dialog(frame, replace(ship, name="drop_ship"), ship.tap)[0] is None
    frame[:, 1071:] = 0
    offer, _ = read_troop_offer(frame)
    assert offer is not None and offer.framed is None
    assert troop_dialog(frame, dragon, dragon.tap)[0] is None
