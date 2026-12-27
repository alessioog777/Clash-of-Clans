"""Asking the clan for troops: what the windows look like, and a model of the way there."""

import frames
import numpy as np
import pytest
from fakes import FakeClock

from cocbot import castle_request
from cocbot.castle_config import CastleConfig
from cocbot.castle_look import (
    field_taken,
    request_free,
    request_ready,
    request_window,
    text_empty,
    window_top,
)
from cocbot.castle_request import PAUSE_S, CastleRequest, CastleResult, CastleRoutine, CastleStatus
from cocbot.errors import ScreenshotError, SessionLocked, WindowMinimized
from cocbot.geometry import Point, Region
from cocbot.scout_layout import contains
from cocbot.screen_groups import UNATTENDED_SCREENS
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

BUTTON_AT, WINDOW_AT = Point(1016, 530), Point(300, 70)
MENU, EDITOR, VILLAGE = Screen.ATTACK_MENU, Screen.ARMY_EDITOR, Screen.VILLAGE


def shown(name: str, at: Point) -> np.ndarray:
    frame = frames.texture(3)
    frames.put(frame, frames.data(f"castle/{name}.png"), at)
    return frame


def test_only_the_button_without_a_price_is_free():
    free = shown("button_free", BUTTON_AT)
    assert request_free(free) and request_ready(free)
    assert not request_free(shown("button_gems", BUTTON_AT))
    assert not request_free(frames.texture(3))


@pytest.mark.parametrize(
    ("name", "empty"), [("window_text", False), ("window_empty", True), ("window_caret", True)]
)
def test_the_window_and_its_text(name, empty):
    frame = shown(name, WINDOW_AT)
    assert request_window(frame) and text_empty(frame) is empty
    assert frames.shipped_classifier().classify(frame).screen is Screen.UNKNOWN
    assert not request_window(frames.texture(3)) and not text_empty(frames.texture(3))


def test_an_empty_field_alone_does_not_prove_the_tap():
    before = window_top(shown("window_text", WINDOW_AT))
    risen = shown("window_caret", WINDOW_AT)
    assert field_taken(risen, before)
    assert not field_taken(risen, window_top(risen))
    assert not field_taken(shown("window_text", WINDOW_AT), before + 20)


class Sim:
    """village - menu - editor - window; a tap elsewhere than on a button is ``bad``."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.state, self.free, self.text = "village", True, True
        self.sent, self.taps, self.bad, self.ignore = 0, [], [], []
        self.keeps_text = False
        # A full castle: the same "+" on a grey button, and a tap on it does nothing.
        self.grey = False
        self.fails_in = ""
        self.breaks: tuple[str, Exception] | None = None
        # What the game does right before a picture: (state, how many pictures later, what).
        self.later: tuple[str, int, str] | None = None
        self.send_hangs = self.lags = False
        self.free_from = 0.0
        self.thin = self.focus = False

    def screenshot(self):
        self.clock.sleep(0.1)
        if self.fails_in == self.state:
            self.fails_in = ""
            raise ScreenshotError("no picture")
        if self.later is not None and self.later[0] == self.state:
            state, wait, what = self.later
            self.later = (state, wait - 1, what) if wait else None
            if not wait and what == "price":
                self.free = False
            elif not wait:
                self.text = True
        return self.state

    def tap(self, point: Point) -> None:
        if self.breaks is not None and self.breaks[0] == self.state:
            error, self.breaks = self.breaks[1], None
            raise error
        self.taps.append(self.state)
        if self.state in self.ignore:
            self.ignore.remove(self.state)
            return
        on = {
            "village": [(Region(20, 626, 110, 110), "menu")],
            "menu": [(Region(24, 692, 128, 46), "editor"), (Region(700, 100, 480, 600), "village")],
            "editor": [(Region(1088, 108, 36, 36), "menu"), (Region(1020, 535, 100, 50), "ask")],
            "window": [
                (Region(350, 325, 500, 110), "text"),
                (Region(628, 446, 210, 104), "send"),
                (Region(362, 446, 210, 104), "editor"),
            ],
        }[self.state]
        to = next((to for region, to in on if contains(region, point)), None)
        if (
            to is None
            or (to == "ask" and (self.grey or not self.free))
            or (to == "send" and self.text)
        ):
            self.bad.append((self.state, point))
        elif to == "text":
            self.text, self.focus = self.keeps_text, True
        elif to == "send":
            self.sent += 1
            self.free, self.state = self.send_hangs, "editor"
            self.free_from = self.clock() + (2.0 if self.lags else 0.0)
        else:
            self.state = "window" if to == "ask" else to


class Looks:
    screens = {"village": VILLAGE, "menu": MENU, "editor": EDITOR}

    def classify(self, frame) -> Classification:
        return Classification(self.screens.get(frame, Screen.UNKNOWN), 1.0, ())

    def shows(self, frame, screens) -> bool:
        return self.screens.get(frame, Screen.UNKNOWN) in screens


@pytest.fixture
def make(monkeypatch):
    clock = FakeClock()
    sim = Sim(clock)
    looks = {
        "request_free": lambda f: f == "editor" and (sim.free or clock() < sim.free_from),
        "request_ready": lambda f: f == "editor" and sim.free and not sim.grey,
        "request_window": lambda f: f == "window",
        # A thin letter is taken for the caret.
        "text_empty": lambda f: f == "window" and (sim.thin or not sim.text),
        "field_taken": lambda f, before: f == "window" and sim.focus and not sim.text,
        "window_top": lambda f: 96 if f == "window" else None,
    }
    for name, look in looks.items():
        monkeypatch.setattr(castle_request, name, look)
    layout = frames.shipped_scout_layout()

    def run() -> CastleResult:
        return CastleRequest(sim, Looks(), layout, 1.0, sleep=clock.sleep, clock=clock).run()

    return sim, run


def test_a_request_goes_out_without_a_text(make):
    sim, run = make
    assert run() == CastleResult(CastleStatus.SENT, "", True)
    assert (sim.sent, sim.state, sim.bad) == (1, "village", [])


def test_a_button_with_a_price_is_never_tapped(make):
    sim, run = make
    sim.free = False
    result = run()
    assert (result.status, result.home) == (CastleStatus.NOT_FREE, True)
    assert sim.sent == 0 and sim.bad == [] and "window" not in sim.taps


def test_a_full_castle_is_no_failure(make):
    sim, run = make
    sim.grey = True
    result = run()
    assert (result.status, result.home) == (CastleStatus.NOT_FREE, True)
    # The one tap in the editor is its X.
    assert sim.taps.count("editor") == 1 and sim.bad == [] and sim.sent == 0
    routine = CastleRoutine(CastleConfig(True, 1200, 600, 1500, 90), 2.0, lambda _device: run())
    for at in (10.0, 610.0, 1210.0, 1810.0):
        assert routine.due(tick(at))
        routine.handle(tick(at))
    assert routine.failures == 0 and not routine.due(tick(2409.0)) and routine.due(tick(2410.0))


def test_a_text_that_stays_is_not_sent(make):
    sim, run = make
    sim.keeps_text = True
    result = run()
    assert result.status is CastleStatus.FAILED and result.home
    assert sim.sent == 0 and sim.bad == []


@pytest.mark.parametrize("state", ["village", "menu", "window"])
def test_a_swallowed_tap_is_repeated(make, state):
    sim, run = make
    sim.ignore = [state]
    assert run().status is CastleStatus.SENT and sim.sent == 1 and sim.bad == []


@pytest.mark.parametrize("state", ["menu", "editor", "window"])
def test_a_picture_that_fails_ends_the_call_at_home(make, state):
    sim, run = make
    sim.fails_in = state
    result = run()
    assert result.status is CastleStatus.FAILED and result.home and sim.bad == []
    assert sim.sent == 0


@pytest.mark.parametrize("text", [True, False])
def test_the_field_is_always_emptied_first(make, text):
    sim, run = make
    sim.text = text
    assert run().status is CastleStatus.SENT
    assert sim.taps.count("window") == 2 and sim.bad == []


def test_a_price_between_the_look_and_the_tap(make):
    sim, run = make
    # Two looks, the first picture of the tap, and then the price in the second one.
    sim.later = ("editor", 3, "price")
    result = run()
    assert result.status is CastleStatus.FAILED and result.home
    assert sim.bad == [] and "window" not in sim.taps


def test_a_swallowed_tap_on_the_castle_button_is_not_repeated(make):
    sim, run = make
    sim.ignore = ["editor"]
    result = run()
    assert result.status is CastleStatus.FAILED and result.home
    # The one on the button and the X.
    assert sim.taps.count("editor") == 2 and sim.sent == 0


def test_a_text_that_comes_back_is_not_sent(make):
    sim, run = make
    sim.keeps_text = False
    # Two looks, two pictures for the tap into the field, one that sees it empty, and the
    # first one of the tap on "Send".
    sim.later = ("window", 6, "text")
    result = run()
    assert result.status is CastleStatus.FAILED and result.home
    assert sim.sent == 0 and sim.bad == []


def test_a_button_that_changes_late_is_a_request_that_went_out(make):
    sim, run = make
    sim.lags = True
    assert run().status is CastleStatus.SENT and sim.sent == 1


def test_a_request_the_game_does_not_confirm_is_unclear(make):
    sim, run = make
    sim.send_hangs = True
    result = run()
    assert result.status is CastleStatus.UNCLEAR and result.home and sim.sent == 1


@pytest.mark.parametrize("error", [SessionLocked("locked"), WindowMinimized("minimized")])
@pytest.mark.parametrize("state", ["editor", "window"])
def test_a_locked_or_minimized_window_ends_the_call(make, error, state):
    sim, run = make
    sim.breaks = (state, error)
    with pytest.raises(type(error)):
        run()
    assert sim.sent == 0
    # The editor left open that way: the main loop restarts a game that stays there.
    assert Screen.ARMY_EDITOR in UNATTENDED_SCREENS


def test_a_thin_letter_is_not_sent_when_the_field_ignores_the_tap(make):
    sim, run = make
    sim.thin, sim.ignore = True, ["window"] * 2
    result = run()
    assert result.status is CastleStatus.FAILED and result.home and sim.sent == 0


def test_send_is_tapped_once(make):
    sim, run = make
    # The tap into the field arrives, the one on "Send" does not.
    real, sends = sim.tap, []

    def tap(point):
        if sim.state == "window" and sim.focus and not sends:
            sends.append(point)
            sim.ignore = ["window"]
        real(point)

    sim.tap = tap
    result = run()
    assert result.status is CastleStatus.UNCLEAR and result.home and len(sends) == 1
    assert sim.sent == 0 and [b for b in sim.bad if b[0] == "window"] == []


def test_a_lock_on_the_way_home_and_the_next_try(make):
    sim, run = make
    sim.free, sim.breaks = False, ("editor", SessionLocked("locked"))
    with pytest.raises(SessionLocked):
        run()

    def locked(device):
        raise SessionLocked("locked")

    routine = CastleRoutine(CastleConfig(True, 1200, 600, 1500, 90), 2.0, locked)
    with pytest.raises(SessionLocked):
        routine.handle(tick(10.0))
    assert not routine.due(tick(609.0)) and routine.due(tick(610.0))


def tick(at: float, screen: Screen = VILLAGE) -> TickContext:
    seen = Classification(screen, 1.0, ())
    state = GameState()
    state.update_screen(screen, 1.0, 0.0)
    return TickContext(None, None, state, None, seen, at)


def test_when_the_routine_asks():
    results = [CastleStatus.SENT, CastleStatus.NOT_FREE, *[CastleStatus.FAILED] * 3]
    results += [CastleStatus.UNCLEAR, CastleStatus.SENT]
    calls = []

    def start(device):
        calls.append(device)
        return CastleResult(results[len(calls) - 1], "")

    routine = CastleRoutine(CastleConfig(True, 1200, 600, 1500, 90), 2.0, start)
    for at, count in (
        (1.0, 0), (10.0, 1), (1209.0, 1), (1210.0, 2), (1809.0, 2), (1810.0, 3), (2410.0, 4),
        (3010.0, 5), (3010.0 + PAUSE_S - 1, 5), (3010.0 + PAUSE_S, 6), (15010.0, 7),
    ):  # fmt: skip
        routine.handle(tick(at))
        assert len(calls) == count


def test_the_shipped_config_asks_nobody(config):
    assert not config.castle.enabled
    assert castle_request.make_castle_routine(config, None) is None
