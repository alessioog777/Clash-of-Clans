"""A run that starts on the attack menu or the army window closes it and plays on."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice
from supervisor_rig import Rig, events
from wide_game import WideGame, wide_picture

from cocbot.geometry import Point
from cocbot.handlers import build_registry
from cocbot.left_open import CLOSE_AT, MAX_TAPS, STAY_S
from cocbot.state import Screen
from cocbot.vision import Classification

MENU, WINDOW, VILLAGE = Screen.ATTACK_MENU, Screen.ARMY_WINDOW, Screen.VILLAGE
EDITOR = Screen.ARMY_EDITOR


class Game(FakeDevice):
    """Shows ``screens`` one after the other; a tap closes the first unless it is ``deaf``."""

    def __init__(self, *screens: Screen, deaf: bool = False) -> None:
        super().__init__([frames.village_frame(1)], frames.SIZE)
        self.screens, self.deaf, self.looks = list(screens), deaf, 0
        self.taps: list[Point] = []

    def screenshot(self):
        self.looks += 1
        frame = frames.village_frame(1).copy()
        frame[0, 0] = self.looks % 250  # never frozen
        return frame

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        if not self.deaf:
            del self.screens[0]


class Told:
    """A classifier that is told the screen by the game."""

    has_definitions = True

    def __init__(self, game: Game) -> None:
        self.game = game

    def defines(self, screen: Screen) -> bool:
        return True

    def classify(self, frame) -> Classification:
        return Classification(self.game.screens[0], 1.0, ())


@pytest.fixture
def play(window_config, clock, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")

    def build(game):
        config = replace(
            window_config, village=replace(window_config.village, collect_enabled=False)
        )
        classifier = Told(game)
        registry = build_registry(
            config, classifier, sleep=clock.sleep, farm=lambda _village: lambda ctx: None
        )
        rig = Rig(config, clock, connects=[game] * 9, classifier=classifier, registry=registry,
                  size=frames.SIZE)  # fmt: skip
        rig.supervisor.startup()
        return rig

    return build


def test_the_menu_is_closed_beside_its_cards(play, clock, caplog):
    game = Game(MENU, VILLAGE)
    rig, began = play(game), clock()
    while game.screens[0] is not VILLAGE:
        rig.tick()
        assert clock() - began < 30
    assert game.taps == [CLOSE_AT[MENU]] and clock() - began >= STAY_S
    rig.ticks(20)
    assert len(game.taps) == 1 and len(events(caplog, "left_open_tap")) == 1


@pytest.mark.parametrize("window", [WINDOW, EDITOR])
def test_the_window_first_and_then_the_menu_behind_it(play, window):
    game = Game(window, MENU, VILLAGE)
    play(game).ticks(30)
    assert game.taps == [CLOSE_AT[window], CLOSE_AT[MENU]] and game.screens == [VILLAGE]


def test_nothing_is_tapped_when_the_second_look_shows_something_else(play):
    game = Game(MENU)
    rig = play(game)
    told = rig.supervisor._classifier
    classify, seen = told.classify, []

    def every_other(frame):  # the look of the main loop, then the one before the tap
        seen.append(classify(frame))
        return seen[-1] if len(seen) % 2 else Classification(Screen.ATTACK_SEARCH, 1.0, ())

    rig.ticks(3)
    told.classify = every_other
    rig.ticks(4)
    assert len(seen) >= 2 and game.taps == []


def test_a_menu_that_stays_gets_the_game_restarted(play, caplog):
    game = Game(MENU, deaf=True)
    rig = play(game)
    for _ in range(100):
        rig.tick()
        if events(caplog, "game_restart"):
            break
    assert len(game.taps) == MAX_TAPS and events(caplog, "game_restart")


@pytest.mark.parametrize("name, screen", [("attack_menu", MENU), ("army", EDITOR)])
def test_the_places_at_16_9(window_config, name, screen):
    game = WideGame(window_config, wide_picture(name))
    assert frames.shipped_classifier().classify(game.device.screenshot()).screen is screen
    there = game.tapped(CLOSE_AT[screen])
    height, width = game.picture.shape[:2]
    if screen is EDITOR:  # the middle of the red X in the picture
        assert abs(there.x - 1481) <= 6 and abs(there.y - 123) <= 6
    else:  # on the village right of the cards, left of the buttons at the edge
        assert 0.76 * width < there.x < 0.90 * width and 0.55 * height < there.y < 0.80 * height
