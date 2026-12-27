import numpy as np
import pytest
from frames import data

from cocbot import night_vision as nv
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.night_layout import CHANGE_CLOSE
from cocbot.night_tap import allowed
from cocbot.state import Resources


def night(name):
    return data(f"night/{name}")


@pytest.mark.parametrize(
    ("name", "gold", "elixir", "gems"),
    [
        ("village.jpg", 8852, 834553, 2870),
        ("village_shifted.jpg", 152852, 978553, 2884),
        ("outpost.jpg", 86790, 96761, 2884),
        ("clock_bar.png", 152852, 978553, 2884),
    ],
)
def test_counters_of_the_village(name, gold, elixir, gems):
    assert nv.night_resources(night(name)) == Resources(gold=gold, elixir=elixir, gems=gems)


def test_counters_beside_the_open_panel():
    frame = night("menu_busy.png")
    assert nv.night_resources(frame, panel_open=True) == Resources(
        gold=1086790, elixir=96513, gems=2884
    )
    assert nv.night_resources(frame) == Resources()


def test_stars_builders_and_laboratory():
    frame = night("village.jpg")
    assert nv.star_counter(frame) == (1, 9)
    assert (nv.builders_free(frame), nv.lab_free(frame)) == ((2, 2), (1, 1))
    frame = night("outpost.jpg")  # the bonus of the day is earned: no counter
    assert nv.star_counter(frame) is None
    assert (nv.builders_free(frame), nv.lab_free(frame)) == ((0, 2), (1, 1))
    busy = night("menu_busy.png")
    assert nv.builders_free(busy, panel_open=True) == (1, 2)
    assert nv.lab_free(busy, panel_open=True) == (1, 1)


def test_the_village_is_shown_only_when_nothing_dims_it():
    frame = night("village.jpg")
    assert nv.night_village_shown(frame)
    assert not nv.night_village_shown((frame * 0.55).astype(np.uint8))
    assert not nv.night_village_shown(night("menu_1.png"))


def test_the_cart_is_emptied_only_by_a_green_button():
    seen = nv.cart_window(night("cart.png"))
    assert seen is not None and seen.collect == Point(912, 631)
    assert abs(seen.close.x - 1048) <= 3 and abs(seen.close.y - 75) <= 3
    grey = night("cart.png").copy()
    button = grey[600:660, 840:985]
    button[:] = button.mean(axis=2, keepdims=True).astype(np.uint8)
    seen = nv.cart_window(grey)
    assert seen is not None and seen.collect is None
    assert nv.cart_window(night("dialog.png")) is None


@pytest.mark.parametrize("name", ["clock_bar.png", "clock_moved.jpg"])
def test_the_free_boost_is_found_by_its_words(name):
    bar = nv.clock_bar(night(name))
    assert bar is not None and bar.free_boost is not None
    assert abs(bar.free_boost.x - 707) <= 2 and abs(bar.free_boost.y - 628) <= 2


def test_a_clock_tower_without_free_boost_offers_nothing_else():
    """The hammer and the potion beside it are never an answer."""
    frame = night("clock_bar.png").copy()
    frame[555:655, 655:755] = 90
    bar = nv.clock_bar(frame)
    assert bar is not None and bar.free_boost is None
    frame[555:655, 655:755] = night("clock_bar.png")[555:655, 762:862]  # the potion
    bar = nv.clock_bar(frame)
    assert bar is not None and bar.free_boost is None
    assert nv.clock_bar(night("village.jpg")) is None


def test_windows_and_their_buttons():
    assert nv.boost_dialog(night("boost.png")) == Point(604, 488)
    assert nv.boost_dialog(night("dialog.png")) is None
    assert nv.star_bonus_okay(night("bonus.png")) == Point(601, 574)
    assert nv.star_bonus_okay(night("boost.png")) is None
    for reader, name, at in (
        (nv.start_window, "start.png", Point(1044, 149)),
        (nv.army_window, "army.png", Point(1044, 153)),
        (nv.upgrade_window, "dialog.png", Point(976, 101)),
        (nv.boost_close, "boost.png", Point(848, 217)),
    ):
        seen = reader(night(name))
        assert seen is not None and abs(seen.x - at.x) <= 3 and abs(seen.y - at.y) <= 3
        assert reader(night("cart.png")) is None


def test_the_stars_of_a_result():
    first, both = nv.result_screen(night("result.png")), nv.result_screen(night("result_six.png"))
    assert first is not None and both is not None
    assert (first.stars, both.stars) == (3, 6)
    assert first.button == Point(600, 632)
    assert nv.result_screen(night("bonus.png")) is None


def test_a_frame_of_another_size_is_refused():
    with pytest.raises(VisionError):
        nv.night_resources(np.zeros((10, 10, 3), np.uint8))


def test_the_star_counter_is_gone_once_the_bonus_is_earned():
    for name in ("village_zoomed.jpg", "clock_moved.jpg", "outpost.jpg"):
        assert nv.star_counter_gone(data(f"night/{name}")), name
    for name in ("village.jpg", "village_shifted.jpg", "menu_1.png", "bonus.png"):
        assert not nv.star_counter_gone(data(f"night/{name}")), name
    unread = data("night/village.jpg").copy()
    unread[593:619, 50:96] = 60  # only the digits
    assert nv.star_counter(unread) is None and not nv.star_counter_gone(unread)


def test_the_window_change_troops():
    frame = data("night/fight/scout_b.jpg").copy()
    assert not nv.change_window(frame)
    frame[440:] = data("night/fight/change_troops.jpg")
    assert nv.change_window(frame)
    # The place that closes it lies above the window, on its frame a tap does nothing.
    assert CHANGE_CLOSE.y < 440 and allowed("change_close", CHANGE_CLOSE)
    assert not allowed("change_close", Point(251, 472))
