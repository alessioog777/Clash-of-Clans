"""The windows of a wall ring and the bar without rings, on real crops of 21.12.
(``menu_live_walls``), and the points the ring inputs may reach. No input."""

import menu_live_walls as lw
import numpy as np
import pytest

from cocbot.errors import UpgradeError
from cocbot.geometry import Point
from cocbot.upgrade_menu_kinds import KINDS
from cocbot.upgrade_menu_points import RING_CONFIRM_POINT, RING_USE_POINT
from cocbot.upgrade_menu_ring import (
    ring_bar_problem,
    ring_button,
    ring_dialog_problem,
    ring_use_point,
    ring_use_problem,
)
from cocbot.upgrade_menu_tap import check_menu_point
from cocbot.upgrade_menu_wall import bar_problem, read_wall_bar, wall_button


def scene(steps, state):
    game = lw.LiveWallGame(steps=steps)
    game.state = state
    return game.frame()


def test_the_bar_with_rings_shows_the_ring_button_right_of_the_beige_ones():
    frame = scene(lw.RING, "bar")
    bar = read_wall_bar(frame)
    assert (bar.level, bar.ring) == (12, True)
    assert [b.centre for b in bar.buttons] == [lw.RING_GOLD, lw.RING_ELIXIR]
    assert ring_button(frame) == lw.RING_BUTTON
    assert ring_bar_problem(frame, level=12, price=750_000) == ""
    assert ring_bar_problem(frame, level=11, price=750_000).startswith("banner_level")


def test_the_bar_without_rings_has_its_beige_buttons_further_right():
    frame = scene(lw.W10, "bar")
    bar = read_wall_bar(frame)
    assert (bar.level, bar.ring) == (10, False)
    assert [(b.centre, b.resource, b.price) for b in bar.buttons] == [
        (lw.BARE_GOLD, "gold", 250_000),
        (lw.BARE_ELIXIR, "elixir", 250_000),
    ]
    # No ring button: never a ring target, and the beige buttons pass the wall bar's check.
    assert ring_button(frame) is None
    assert ring_bar_problem(frame, level=10, price=250_000) == "no_ring"
    assert bar_problem(bar, level=10, resource="elixir", price=250_000) == ""
    point = wall_button(frame, level=10, resource="elixir", price=250_000)
    assert point == lw.BARE_ELIXIR and check_menu_point("wall_bar", point) == point


def test_the_ring_dialog_confirms_with_the_ring_only():
    frame = scene(lw.RING, "ring_dialog")
    assert ring_dialog_problem(frame, 13) == ""
    assert ring_dialog_problem(frame, 12) == "level"
    # A wall dialog paid with elixir is no ring dialog (its green confirm, no ring label).
    assert ring_dialog_problem(scene(lw.W10, "dialog"), 11) == "ring_label"
    # The menu or the ring window are no dialog at all.
    assert ring_dialog_problem(scene(lw.RING, "bar"), 13) == "title"
    assert ring_dialog_problem(scene(lw.RING, "ring_use"), 13) == "title"


def test_the_ring_window_and_its_button():
    frame = scene(lw.RING, "ring_use")
    assert ring_use_problem(frame) == "" and ring_use_point(frame) == RING_USE_POINT
    for other in (scene(lw.RING, "bar"), scene(lw.RING, "ring_dialog")):
        assert ring_use_problem(other) == "use_text" and ring_use_point(other) is None
    # The window without its button (painted over): no tap.
    blank = frame.copy()
    blank[430:490, 545:690] = blank[430:490, 340:345].mean(axis=(0, 1)).astype(np.uint8)
    assert ring_use_problem(blank) == "use_button"


# -- where the ring inputs may go --------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "point"),
    [
        ("wall_ring", lw.RING_BUTTON),
        ("ring_confirm", RING_CONFIRM_POINT),
        ("ring_use", RING_USE_POINT),
    ],
)
def test_each_ring_input_reaches_its_button_only(kind, point):
    assert check_menu_point(kind, point) == point
    for other in (lw.RING_GOLD, lw.RING_ELIXIR, lw.BARE_ELIXIR, Point(826, 250), Point(292, 575)):
        with pytest.raises(UpgradeError):
            check_menu_point(kind, other)


def test_the_beige_buttons_never_reach_the_ring():
    for point in (lw.RING_BUTTON, Point(470, 657), Point(540, 640)):
        with pytest.raises(UpgradeError):
            check_menu_point("wall_bar", point)
    assert KINDS["ring_use"].screen.value == "unknown"
