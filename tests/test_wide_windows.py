"""Windows over the open panel at 16:9, the tips of the storages and the ground at night. No
picture of a 16:9 screen shows these windows: they are pasted from 16:10 pictures, in the
middle, as large as the game draws every window there."""

import cv2
import frames
import menu_frames as mf
import menu_live_walls as lw
import menu_row_game as rg
import numpy as np
import pytest
from test_account import DARK, ELIXIR, GOLD, LIT
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import account, menu_filter, night_first
from cocbot import upgrade_menu_screens as screens
from cocbot.geometry import MapPoint, Point, Size
from cocbot.night_ground import FIXED, find_outline
from cocbot.night_tap import allowed
from cocbot.upgrade_menu_ring import ring_use_point
from cocbot.upgrade_menu_wall_row import row_dialog_shown

SIZES = pytest.mark.parametrize("size", [TAKEN, Size(1333, 750), SMALL], ids=str)
UNIT = TAKEN.height / 750
# How far right of its 16:10 place a thing is in a picture 750 high.
MIDDLE, RIGHT = 66.9, 134.2


def pasted(name, crop, at, *, right=MIDDLE, dim=0.5):
    """``crop``, at ``at`` in a frame of 1200x750, drawn over the picture ``name``."""
    picture = (wide_picture(name) * dim).astype(np.uint8)
    h, w = crop.shape[:2]
    x, y = round((at.x + right) * UNIT), round(at.y * UNIT)
    size = (round(w * UNIT), round(h * UNIT))
    there = picture[y : y + size[1], x : x + size[0]]
    big = cv2.resize(crop, size, interpolation=cv2.INTER_CUBIC)
    there[:] = big[: there.shape[0], : there.shape[1]]
    return picture


def shown(config, picture, size=TAKEN):
    if size != TAKEN:
        picture = cv2.resize(picture, (size.width, size.height), interpolation=cv2.INTER_AREA)
    game = WideGame(config, picture)
    return game, game.device.screenshot()


@SIZES
@pytest.mark.parametrize("behind", ["builder_menu", "sel_bar"])
def test_a_window_over_the_panel_is_read_as_at_16_10(window_config, behind, size):
    row = pasted(behind, lw.crop("row_dlg_gold35"), rg.ROW_DLG_AT)
    game, frame = shown(window_config, row, size)
    assert game.layout == "window" and row_dialog_shown(frame)
    ring = pasted(behind, lw.crop("ring_use"), lw.USE_AT)
    game, frame = shown(window_config, ring, size)
    point = ring_use_point(frame)
    assert game.layout == "window" and point is not None
    assert abs(point.x - 597) <= 3 and abs(point.y - 456) <= 3


@SIZES
def test_upgrade_locked_over_the_panel_is_closed_with_its_x(window_config, size):
    # Whole, with the part of the window that lies over the panel.
    whole = mf.th_blocked_frame()[70:670, 205:995]
    game, frame = shown(window_config, pasted("builder_menu", whole, mf.TH_AT), size)
    found = screens.th_blocked_x(frame)
    assert game.layout == "window" and found is not None
    assert abs(found.x - mf.TH_X.x) <= 3 and abs(found.y - mf.TH_X.y) <= 3


@SIZES
def test_the_question_for_notifications_over_the_panel(window_config, size):
    crop = frames.data("en/notifications.png")
    game, frame = shown(window_config, pasted("builder_menu", crop, Point(309, 173)), size)
    assert game.layout == "window" and screens.not_now(frame) is not None


@SIZES
def test_the_filter_of_the_builders_is_still_known(window_config, size):
    crop = LIT[72:466, 375:886]
    picture = pasted("builder_menu", crop, Point(375, 72 + 2), right=133.8 + 36.1)
    game, frame = shown(window_config, picture, size)
    assert game.layout == "menu_filter"
    assert menu_filter.chosen(frame) == [Point(630, 411)]
    assert menu_filter.window_open(frame)


@pytest.mark.parametrize(
    ("name", "tip", "holds"),
    [("gold", GOLD, 29_000_000), ("elixir", ELIXIR, 29_000_000), ("dark_elixir", DARK, 470_000)],
)
@pytest.mark.parametrize("size", [TAKEN, Size(1333, 750)], ids=str)
def test_the_tip_of_every_storage_is_read(window_config, name, tip, holds, size):
    ys, xs = np.nonzero(tip.max(axis=2))
    x, y = int(xs.min()), int(ys.min())
    crop = tip[y : ys.max() + 1, x : xs.max() + 1]
    picture = pasted("back", crop, Point(x, y), right=RIGHT, dim=1)
    game, frame = shown(window_config, picture, size)
    assert game.layout == "storage_tip" and account.tip_open(frame, name)
    assert account.read_capacity(frame, name) == holds


# -- the ground at night ---------------------------------------------------------------------------


def test_no_place_of_the_night_lies_under_the_pills(window_config):
    game, frame = shown(window_config, wide_picture("night_scout1"))
    # By hand: "Heroes Boosted" ends at 627 of the picture.
    under = [game.tapped(MapPoint(x, y)) for x in range(300, 480, 3) for y in range(515, 570, 3)]
    assert not any(at and at.x <= 627 and 650 <= at.y <= 705 for at in under)
    assert not all(allowed("ground", point) for point in FIXED)
    for outline in (None, find_outline(frame)):
        places, spare = night_first.first_places(frame, outline, 7)
        assert places
        assert all(game.tapped(MapPoint.of(point)) for point in (*places, *spare))


def test_a_building_beside_the_pills_is_no_free_ground(window_config):
    """The walls around the cannon right of "Heroes Boosted"."""
    _, frame = shown(window_config, wide_picture("night_scout1"))
    away = night_first.free(frame)
    assert float(np.count_nonzero(away[540:585, 480:518] == 0)) > 0.8 * 45 * 38
