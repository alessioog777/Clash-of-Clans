"""What a 16:9 screen gets: no change of the screen, a sharp window, and a clear "not ready"
instead of a tap where no picture of such a screen has shown the way."""

import logging

import numpy as np
import pytest
from fakes import FakeRunner, FakeWindow, FakeWindowApi
from frames import shipped_classifier
from night_game import NightGame
from test_apprentice_run import routine, tick
from test_night_flow import ALL, make_flow, stub
from war_game import WarGame

from cocbot import scaled
from cocbot.app_english import english
from cocbot.app_text import _BY_END, _NOT_READY
from cocbot.config import load_config
from cocbot.doctor import run_checks
from cocbot.errors import ShapeNotReadyError
from cocbot.events import is_fatal
from cocbot.geometry import Size
from cocbot.night_flow import Part
from cocbot.panel_ends import NOT_READY
from cocbot.run_cli import _not_wide
from cocbot.war_hand import WarHand, WarStatus, make_war_hand
from cocbot.war_list import TeamHand
from cocbot.window import GameWindow, WindowDevice


@pytest.fixture
def wide_screen():
    with scaled.reading_wide():
        yield


def test_a_ranked_run_does_nothing(wide_screen):
    calls = []
    with pytest.raises(ShapeNotReadyError, match="ranked attacks: not ready on a 16:9") as error:
        _not_wide(calls.append)(None)
    assert calls == [] and is_fatal(error.value)


def test_a_ranked_run_goes_on_at_16_10():
    calls = []
    _not_wide(calls.append)("the village")
    assert calls == ["the village"]


def war_hand(game, kind=WarHand):
    return make_war_hand(
        load_config(),
        shipped_classifier(),
        game,
        dry_run=False,
        save=lambda _frame, _label: None,
        sleep=game.clock.sleep,
        clock=game.clock,
        kind=kind,
    )


def test_the_bases_of_a_war_are_not_opened(wide_screen):
    game = WarGame()
    with pytest.raises(ShapeNotReadyError):
        war_hand(game, TeamHand).run()
    assert game.taps == []


def test_a_look_at_the_maps_of_the_war_is_allowed(wide_screen):
    assert war_hand(WarGame()).run().status is WarStatus.DONE


def test_the_night_village_leaves_the_upgrades_alone(monkeypatch, wide_screen):
    calls: list = []
    flow = make_flow(monkeypatch, NightGame())
    stub(monkeypatch, flow, calls)
    flow._build(ALL, battle_planned=True)
    assert calls == []
    assert any("not ready on a 16:9 screen" in note for note in flow.hand.result.notes)


def test_the_elixir_cart_is_left_alone_but_the_rest_goes_on(monkeypatch, wide_screen):
    calls: list = []
    flow = make_flow(monkeypatch, NightGame())
    stub(monkeypatch, flow, calls)
    flow._gather(frozenset({Part.COLLECT, Part.CART}))
    assert calls == [("bubbles",)]
    assert flow.hand.result.notes == ["elixir cart: not ready on a 16:9 screen yet"]


def test_the_cart_is_emptied_at_16_10(monkeypatch):
    calls: list = []
    flow = make_flow(monkeypatch, NightGame())
    stub(monkeypatch, flow, calls)
    flow._gather(frozenset({Part.COLLECT, Part.CART}))
    assert calls == [("bubbles",), ("cart",)]


def test_the_apprentice_is_left_alone_and_that_is_said_once(wide_screen, caplog):
    caplog.set_level(logging.INFO)
    helper, calls = routine([])
    helper.handle(tick(10.0))
    helper.handle(tick(20.0))
    assert calls == [] and helper.next_at is None
    assert [r.message for r in caplog.records if "apprentice" in r.message] == [
        'event=apprentice_skipped why="not ready on a 16:9 screen yet"'
    ]


def test_the_window_says_that_the_mode_is_not_ready():
    assert dict(_BY_END)[NOT_READY] is _NOT_READY
    assert _NOT_READY.fix == "Fix it"
    assert "16:9" in _NOT_READY.title
    # A ranked run may have fought before the game came back as 16:9.
    assert "did not go on" in _NOT_READY.text and "nothing" not in _NOT_READY.text
    assert "16:9" in english(NOT_READY)


# -- the window -------------------------------------------------------------------------------


def opened(window_config, clock, largest: Size, steps=range(20, 0, -1)):
    """A PC whose game shows the largest 5 % step of ``largest`` that fits the window."""

    def surface(client: Size) -> Size:
        sizes = (Size(largest.width * s // 20, largest.height * s // 20) for s in steps)
        return next(s for s in sizes if s.width <= client.width and s.height <= client.height)

    api = FakeWindowApi([FakeWindow()])
    api.surface_for = surface
    api.windows[0].surface = surface(api.windows[0].client)
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    return window, WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=clock.sleep)


@pytest.mark.parametrize("largest", [Size(1904, 1071), Size(1613, 907), Size(1433, 806)], ids=str)
def test_the_window_becomes_as_sharp_as_the_usual_one(window_config, clock, largest):
    window, device = opened(window_config, clock, largest)
    assert device.screenshot().shape == (750, 1200, 3)
    assert device.wide and window.fit.surface.height >= 750


def test_a_small_screen_gives_the_largest_picture_it_has(window_config, clock):
    window, device = opened(window_config, clock, Size(1147, 645))
    assert device.screenshot().shape == (750, 1200, 3)
    assert device.wide and window.fit.surface == Size(1147, 645)


def test_a_small_screen_is_not_asked_again_and_again_for_more(window_config, clock):
    """1366x768: Windows makes no window larger than about the screen."""
    window, device = opened(window_config, clock, Size(1224, 688))
    api, most = window._api, Size(1368, 738)
    resize = api.resize_client
    api.resize_client = lambda hwnd, size: resize(
        hwnd, Size(min(size.width, most.width), min(size.height, most.height))
    )
    device.screenshot()
    assert device.wide and window.fit.surface == Size(1224, 688)
    assert api.count("resize_client") <= 6  # it was 31


@pytest.mark.parametrize("surface", [Size(1613, 907), Size(1147, 645)], ids=str)
def test_the_doctor_says_that_16_9_is_fine(window_config, surface):
    client = Size(surface.width, surface.height + 1)
    api = FakeWindowApi([FakeWindow(client=client, surface=surface)])
    api.frames = [np.full((client.height, client.width, 3), 90, np.uint8)]
    rows = {row.name: row for row in run_checks(window_config, FakeRunner(), window_api=api)}
    size = next(row for row in rows.values() if "16:9" in row.detail)
    assert size.status == "ok" and size.detail == f"{surface} (16:9), read as 1200x750"
    assert rows["screenshot"].status == "ok"
