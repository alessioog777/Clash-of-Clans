"""How a 16:9 picture becomes a frame and how a point goes back (``wide_view``)."""

import time

import cv2
import numpy as np
import pytest
from fakes import FakeWindow, FakeWindowApi, make_frame
from frames import enemy_frame, shipped_scout_layout, village_frame
from wide_game import HWND, SMALL, TAKEN, WideGame, wide_picture

from cocbot import scaled, wide_view
from cocbot.geometry import MapPoint, Point, Size
from cocbot.loot import read_loot
from cocbot.wide_layouts import BATTLE, FRAME, LAYOUTS, VILLAGE
from cocbot.wide_view import View, WideEye, hidden
from cocbot.window import GameWindow, WindowDevice

SIZE = Size(1200, 750)
SURFACES = [SMALL, TAKEN, Size(1360, 765), Size(1920, 1080)]


# -- nothing changes on a 16:10 screen ------------------------------------------------------------


@pytest.mark.parametrize("surface", [SIZE, Size(1446, 904), Size(1286, 804)])
def test_a_16_10_picture_and_its_points_go_the_way_they_always_went(
    window_config, clock, surface, monkeypatch
):
    def never(*_args, **_more):
        raise AssertionError("this way is for 16:9 only")

    for name in ("pick", "warp", "View"):
        monkeypatch.setattr(wide_view, name, never)
    picture = make_frame(surface, 7)
    api = FakeWindowApi([FakeWindow(client=surface, surface=surface)])
    api.surface_for = lambda _client: surface
    api.frames = [picture]
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    window._fitted = HWND
    device = WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=clock.sleep)
    wanted = picture
    if surface != SIZE:
        wanted = cv2.resize(picture, (1200, 750), interpolation=cv2.INTER_CUBIC)
    assert np.array_equal(device.screenshot(), wanted)
    assert not scaled.wide() and not device.wide
    captures = api.count("capture_client")
    for x, y in ((0, 0), (17, 23), (600, 375), (1199, 749), (1150, 660), (70, 590)):
        for point in (Point(x, y), MapPoint(x, y)):
            api.calls.clear()
            device.tap(point)
            down = next(call[2] for call in api.calls if call[0] == "mouse_down")
            assert down == Point(
                round((x + 0.5) * surface.width / 1200 - 0.5),
                round((y + 0.5) * surface.height / 750 - 0.5),
            )
            assert not hidden(BATTLE, point)
    assert captures <= 1 and api.count("capture_client") == 0


# -- what is seen is what is tapped ---------------------------------------------------------------


@pytest.mark.parametrize("surface", SURFACES, ids=str)
@pytest.mark.parametrize("layout", LAYOUTS.values(), ids=lambda layout: layout.name)
def test_a_point_goes_to_the_pixel_that_the_frame_shows_there(layout, surface):
    # Every pixel of this picture says where it is.
    rows, columns = np.mgrid[0 : surface.height, 0 : surface.width].astype(np.float32)
    place = cv2.merge([columns, rows, np.ones_like(rows)])
    view = View(layout, surface)
    frame = wide_view.warp(place, layout.base)
    for region in wide_view._ways(layout, view.wide).black:
        region.crop(frame)[:] = 0
    for part in layout.parts:
        part.box.crop(frame)[:] = wide_view.warp(place, part)
    seen = 0
    for y in range(4, 750, 23):
        for x in range(4, 1200, 29):
            target = view.target(Point(x, y))
            column, row, there = frame[y, x]
            if target is None or there < 0.999:
                continue
            assert abs(target.x - column) <= 1.01 and abs(target.y - row) <= 1.01, (x, y)
            seen += 1
    assert seen > 500


@pytest.mark.parametrize("layout", LAYOUTS.values(), ids=lambda layout: layout.name)
def test_what_belongs_to_an_edge_reaches_it(layout):
    """Or a strip of the game would be missing, and a button on it cut."""
    view = View(layout, Size(1600, 900))
    for part in layout.parts:
        box = part.box
        middle = Point(box.x + box.w // 2, box.y + box.h // 2)
        if part.side == "L" and box.x == 0:
            assert view.target(Point(0, middle.y)).x <= 1
        if part.side == "R" and box.x + box.w == FRAME.width:
            assert view.target(Point(FRAME.width - 2, middle.y)).x >= 1597


def test_a_map_point_is_refused_under_a_button_and_never_moved():
    view = View(BATTLE, TAKEN)
    button = Point(1105, 575)  # "Next"
    assert view.target(button).x > 1450
    assert view.target(MapPoint(button.x, button.y)) is None
    free = MapPoint(600, 300)
    assert view.target(free) == view.target(Point(600, 300))
    with scaled.reading_wide():
        assert hidden(BATTLE, button) and not hidden(BATTLE, free)
    assert not hidden(BATTLE, button)


def test_a_drag_is_as_long_as_it_was_asked_for():
    view = View(VILLAGE, Size(1600, 900))
    start, end = view.drag(MapPoint(600, 400), MapPoint(600, 300))
    assert (start.x, start.y - end.y) == (end.x, 120)
    assert view.drag(MapPoint(1140, 660), MapPoint(600, 300)) is None  # it would press Build
    # It may end under a button: the game follows the pointer only.
    assert view.drag(MapPoint(600, 400), MapPoint(1140, 660)) is not None


# -- a game drawn by the test, from pictures of a 16:10 screen ------------------------------------

# (box of the 16:10 frame, the edge the game draws it at): not the table of ``wide_layouts``.
_BATTLE = (((0, 0, 230, 200), "left"), ((945, 0, 255, 130), "right"),
           ((8, 565, 145, 50), "left"), ((1010, 525, 190, 90), "right"))  # fmt: skip
_HOME = (((0, 590, 130, 160), "left"), ((950, 12, 250, 205), "right"),
         ((1070, 570, 130, 180), "right"))  # fmt: skip


def drawn_wide(frame, pieces, height=900):
    """``frame`` as a 16:9 game would show it: each piece at its edge, the rest is map."""
    width, up = height * 16 // 9, height / 750
    game = cv2.resize(frame, (width, round(width / 1.6)), interpolation=cv2.INTER_LINEAR)
    over = (game.shape[0] - height) // 2
    game = cv2.GaussianBlur(game[over : over + height].copy(), (0, 0), 25)
    for (x, y, w, h), edge in pieces:
        piece = cv2.resize(frame[y : y + h, x : x + w], None, fx=up, fy=up)
        left = round(x * up) if edge == "left" else width - round((1200 - x) * up)
        top = round(y * up)
        there = game[top : top + piece.shape[0], left : left + piece.shape[1]]
        there[:] = piece[: there.shape[0], : there.shape[1]]
    return game


def test_the_counters_of_an_enemy_are_read_from_a_drawn_game(window_config):
    frame = enemy_frame(3)
    layout = shipped_scout_layout().loot
    known = read_loot(frame, layout)
    assert known.gold and known.elixir
    game = WideGame(window_config, drawn_wide(frame, _BATTLE))
    seen = read_loot(game.device.screenshot(), layout)
    assert game.layout == "battle"
    assert (seen.gold, seen.elixir, seen.dark_elixir) == (
        known.gold, known.elixir, known.dark_elixir,
    )  # fmt: skip


def test_a_village_drawn_by_the_test_is_known(window_config):
    game = WideGame(window_config, drawn_wide(village_frame(3), _HOME))
    game.device.screenshot()
    assert game.layout == "village"


# -- the game changes between a look and a tap ----------------------------------------------------


def test_an_old_look_is_not_trusted(window_config):
    game = WideGame(window_config, wide_picture("back"))
    now = [100.0]
    game.device._eye = WideEye(lambda: now[0])
    game.device.screenshot()
    build = Point(1130, 670)
    assert game.tapped(build) is not None and game.api.count("capture_client") == 0
    now[0] += 5
    assert game.tapped(build) is not None and game.api.count("capture_client") == 1
    now[0] += 5
    game.show(wide_picture("scout2"))  # the battle has begun, nobody has seen it yet
    assert game.tapped(build) is None


def _moves(game, act):
    game.api.calls.clear()
    act(game.device)
    return [call[2] for call in game.api.calls if call[0] in ("mouse_down", "mouse_wheel")]


ACTS = {
    "tap": lambda device: device.tap(Point(1130, 670)),
    "swipe": lambda device: device.swipe(Point(1130, 670), Point(1130, 600), 100),
    "wheel": lambda device: device.wheel(Point(1130, 670), -1),
}


@pytest.mark.parametrize("act", ACTS.values(), ids=ACTS)
@pytest.mark.parametrize("size", [Size(1440, 810), Size(1760, 990)], ids=str)
def test_a_window_that_was_pulled_since_the_look_is_hit_in_the_right_place(
    window_config, size, act
):
    game = WideGame(window_config, wide_picture("back"))
    game.device.screenshot()
    before = _moves(game, act)
    _pulled(game, wide_picture("back", size))
    after = _moves(game, act)
    assert len(before) == len(after) == 1
    for old, new, part in ((before[0].x, after[0].x, size.width / TAKEN.width),
                           (before[0].y, after[0].y, size.height / TAKEN.height)):  # fmt: skip
        assert abs(old * part - new) <= 2
    # Another kind of screen in the new size: nobody has seen it, so nothing is sent.
    game.device.screenshot()
    _pulled(game, wide_picture("scout2"))
    assert _moves(game, act) == []


def _pulled(game, picture):
    size = Size(picture.shape[1], picture.shape[0])
    game.client = size
    game.api.surface_for = lambda _client: size
    game.api.windows[0].client = game.api.windows[0].surface = size
    game.show(picture)


def test_a_look_before_a_16_10_picture_is_forgotten(window_config):
    game = WideGame(window_config, wide_picture("back"))
    game.device.screenshot()
    usual = make_frame(Size(1446, 904), 7)
    _pulled(game, usual)
    game.device.screenshot()
    assert game.device._eye.view is None and not game.device.wide
    # Back at 16:9, but the game shows something else now: it is looked at anew.
    _pulled(game, wide_picture("scout2"))
    game.tapped(Point(600, 300))
    assert game.api.count("capture_client") == 1


def test_the_look_is_cheap_enough_for_a_battle(window_config):
    game = WideGame(window_config, wide_picture("run_05"))
    times = []
    for _ in range(8):
        begun = time.perf_counter()
        game.device.screenshot()
        times.append(time.perf_counter() - begun)
    # The quickest of them: the machine that runs the tests may be busy.
    assert min(times) < 0.06
