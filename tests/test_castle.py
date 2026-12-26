"""Asking the clan for troops: what the windows look like, and a model of the way there."""

import frames
import numpy as np
import pytest
from fakes import FakeClock

from cocbot import castle_request
from cocbot.castle_config import CastleConfig
from cocbot.castle_look import request_free, request_window, text_empty
from cocbot.castle_request import CastleRequest, CastleResult, CastleRoutine, CastleStatus
from cocbot.errors import ScreenshotError
from cocbot.geometry import Point, Region
from cocbot.scout_layout import contains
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
    assert request_free(shown("button_free", BUTTON_AT))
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


class Sim:
    """village - menu - editor - window; a tap elsewhere than on a button is ``bad``."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.state, self.free, self.text = "village", True, True
        self.sent, self.taps, self.bad, self.ignore = 0, [], [], []
        self.keeps_text = False
        self.fails_in = ""

    def screenshot(self):
        self.clock.sleep(0.1)
        if self.fails_in == self.state:
            self.fails_in = ""
            raise ScreenshotError("no picture")
        return self.state

    def tap(self, point: Point) -> None:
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
        if to is None or (to == "ask" and not self.free) or (to == "send" and self.text):
            self.bad.append((self.state, point))
        elif to == "text":
            self.text = self.keeps_text
        elif to == "send":
            self.sent += 1
            self.free, self.state = False, "editor"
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
        "request_free": lambda f: f == "editor" and sim.free,
        "request_window": lambda f: f == "window",
        "text_empty": lambda f: f == "window" and not sim.text,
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


def tick(at: float, screen: Screen = VILLAGE) -> TickContext:
    seen = Classification(screen, 1.0, ())
    state = GameState()
    state.update_screen(screen, 1.0, 0.0)
    return TickContext(None, None, state, None, seen, at)


def test_when_the_routine_asks():
    results = [CastleStatus.SENT, CastleStatus.NOT_FREE, *[CastleStatus.FAILED] * 3]
    calls = []

    def start(device):
        calls.append(device)
        return CastleResult(results[len(calls) - 1], "")

    routine = CastleRoutine(CastleConfig(True, 1200, 600), 2.0, start)
    for at, count in (
        (1.0, 0), (10.0, 1), (1209.0, 1), (1210.0, 2), (1809.0, 2), (1810.0, 3), (2410.0, 4),
        (3010.0, 5), (9000.0, 5),
    ):  # fmt: skip
        routine.handle(tick(at))
        assert len(calls) == count
    assert routine.stopped


def test_the_shipped_config_asks_nobody(config):
    assert not config.castle.enabled
    assert castle_request.make_castle_routine(config, None) is None
