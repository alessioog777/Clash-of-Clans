"""A window over the village that nobody opened. The real picture is the one of 27.12. (the
profile after a tap on "Battle"; name, tag, clan and leagues are covered)."""

import logging
from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest
from fakes import FakeDevice
from supervisor_rig import Rig, events
from test_farm import Attacks, farm_cfg
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import wide_pick
from cocbot.attack import AttackResult, AttackStatus
from cocbot.errors import SessionLocked, WatchdogGaveUp
from cocbot.farm import Farm
from cocbot.farm_results import AWAY_WAITS_S
from cocbot.geometry import Point, Size
from cocbot.handlers import build_registry
from cocbot.images import read_image
from cocbot.scaled import reading_scaled
from cocbot.state import Screen
from cocbot.stray_window import MAX_TAPS, PLACES, _template, village_behind, window_x
from cocbot.vision import Classification

X = Point(1058, 85)


@pytest.fixture
def profile():
    image = read_image(frames.DATA_DIR / "window" / "profile.webp")
    assert image is not None and image.shape == (750, 1200, 3)
    return image


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


# -- what is seen ------------------------------------------------------------------------------


def test_the_profile_of_27_12_is_unknown_and_its_x_is_found(profile):
    assert frames.shipped_classifier().classify(profile).screen is Screen.UNKNOWN
    assert window_x(profile) == ("profile", X)


def test_the_league_window_of_28_12_hangs_lower_and_is_closed_too():
    """ "You've been promoted!" at the end of a tournament; it covers a part of "Battle"."""
    league = read_image(frames.DATA_DIR / "window" / "league.webp")
    assert frames.shipped_classifier().classify(league).screen is Screen.UNKNOWN
    assert window_x(league) == ("army", Point(1106, 131))


def test_the_notice_of_31_12_is_closed_too():
    """ "Crafted Defense Phase Ended!" after an attack: the farm stood still behind it."""
    notice = read_image(frames.DATA_DIR / "window" / "crafting.webp")
    assert frames.shipped_classifier().classify(notice).screen is Screen.UNKNOWN
    assert window_x(notice) == ("notice", Point(938, 167))


def test_it_is_found_in_a_scaled_picture_too(profile):
    larger = cv2.resize(profile, (1280, 800), interpolation=cv2.INTER_LINEAR)
    again = cv2.resize(larger, (1200, 750), interpolation=cv2.INTER_AREA)
    with reading_scaled():
        kind, point = window_x(again)
    assert kind == "profile" and abs(point.x - X.x) <= 1 and abs(point.y - X.y) <= 1


@pytest.mark.parametrize("place", PLACES, ids=lambda p: f"{p.kind}-{p.region.x}")
def test_every_x_is_found_in_its_place_and_only_when_it_is_lit(profile, place):
    frame = profile.copy()
    frame[40:700, 125:1090] = 90
    assert window_x(frame) is None
    image = _template(place.template).image
    h, w = image.shape[:2]
    x, y = place.region.x + (place.region.w - w) // 2, place.region.y + (place.region.h - h) // 2
    frame[y : y + h, x : x + w] = image
    found = window_x(frame)
    assert found is not None  # one X may fit in the place of its neighbour, two pixels beside
    assert abs(found[1].x - x - w // 2) <= 2 and abs(found[1].y - y - h // 2) <= 2
    # Another window lies over this one: it is dimmed like the village.
    frame[y : y + h, x : x + w] = image // 2
    assert window_x(frame) is None


def test_no_x_counts_without_the_dimmed_village(profile):
    lit = profile.copy()
    lit[600:] = frames.village_frame(1)[600:]
    gone = profile.copy()
    gone[600:, 1090:] = 40  # one of the two buttons is not there
    for frame in (lit, gone, frames.village_frame(1)):
        assert not village_behind(frame) and window_x(frame) is None


# -- 16:9 --------------------------------------------------------------------------------------


def over_wide(profile, size, drawn):
    """The window of the picture in the middle of a real 16:9 village, ``drawn`` times as
    large. No picture of a 16:9 screen shows the profile."""
    picture = (wide_picture("back") * 0.5).astype(np.uint8)
    window = profile[45:705, 105:1097]
    unit = TAKEN.height / 750 * drawn
    big = cv2.resize(window, None, fx=unit, fy=unit, interpolation=cv2.INTER_CUBIC)
    x = round(TAKEN.width / 2 + (105 - 600) * unit)
    y = round(TAKEN.height / 2 + (45 - 375) * unit)
    there = picture[max(y, 0) : y + big.shape[0], x : x + big.shape[1]]
    there[:] = big[max(-y, 0) :][: there.shape[0]]
    if size != TAKEN:
        picture = cv2.resize(picture, (size.width, size.height), interpolation=cv2.INTER_AREA)
    return picture


@pytest.mark.parametrize("size", [TAKEN, Size(1333, 750), SMALL], ids=str)
@pytest.mark.parametrize("drawn", [1.0, 1.051, 1.1036, 1.1115])
def test_the_window_is_closed_at_16_9_as_well(window_config, profile, size, drawn):
    game = WideGame(window_config, over_wide(profile, size, drawn))
    frame = game.device.screenshot()
    assert game.layout == "window" and village_behind(frame)
    kind, point = window_x(frame)
    there = game.tapped(point)
    unit = size.height / 750
    want = (size.width / 2 + 458 * drawn * unit, size.height / 2 - 290 * drawn * unit)
    assert kind == "profile"
    assert abs(there.x - want[0]) <= 4 and abs(there.y - want[1]) <= 4


@pytest.mark.parametrize("name", ["back", "scout1", "run_05", "night_boat", "war_map", "clouds"])
def test_no_other_16_9_picture_has_the_village_behind_it(name):
    for light in (1.0, 0.5):
        picture = (wide_picture(name) * light).astype(np.uint8)
        assert wide_pick.village_behind(picture) is (name == "back" and light == 0.5)


# -- in the main loop --------------------------------------------------------------------------


class Game(FakeDevice):
    """Shows the profile until its X was tapped ``needs`` times."""

    def __init__(self, picture, needs: float) -> None:
        super().__init__([picture], frames.SIZE)
        self.picture, self.needs, self.looks = picture, needs, 0
        self.taps: list[Point] = []
        self.village = frames.village_frame(1)

    def screenshot(self):
        self.looks += 1
        shown = self.picture if self.needs > 0 else self.village
        frame = shown.copy()
        frame[0, 0] = self.looks % 250  # never frozen
        return frame

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        self.needs -= 1


def idle(ctx) -> None:
    """The chores of the village have their own tests."""


class Quick:
    """The shipped classifier takes a tenth of a second per look; here there are two screens."""

    has_definitions = True

    def __init__(self) -> None:
        self.village = frames.village_frame(1)[60:70, 1150:1190]

    def defines(self, screen: Screen) -> bool:
        return True

    def classify(self, frame) -> Classification:
        village = np.array_equal(frame[60:70, 1150:1190], self.village)
        return Classification(Screen.VILLAGE if village else Screen.UNKNOWN, 1.0, ())


@pytest.fixture
def run(window_config, clock):
    def build(device, farm=lambda _village: idle):
        quiet = replace(
            window_config, village=replace(window_config.village, collect_enabled=False)
        )
        classifier = Quick()
        registry = build_registry(quiet, classifier, sleep=clock.sleep, farm=farm)
        rig = Rig(quiet, clock, connects=[device] * 9, classifier=classifier, registry=registry,
                  size=frames.SIZE)  # fmt: skip
        rig.supervisor.startup()
        return rig

    return build


def test_the_window_is_closed_once_it_has_stayed(run, profile, logs):
    game = Game(profile, 1)
    rig = run(game)
    rig.ticks(5)
    assert game.taps == []  # 8 s
    rig.ticks(2)
    assert game.taps == [X] and rig.supervisor.state.screen is Screen.VILLAGE
    (line,) = events(logs, "window_x_tap")
    assert line.getMessage() == "event=window_x_tap kind=profile x=1058 y=85 tap=1/3"
    rig.ticks(60)
    assert len(game.taps) == 1 and not events(logs, "game_restart")


def test_a_window_that_stays_gets_the_game_restarted_and_that_is_capped(run, profile, logs):
    game = Game(profile, float("inf"))
    rig = run(game)
    rig.ticks(31)
    assert len(game.taps) == MAX_TAPS
    (restart,) = events(logs, "game_restart")
    assert "screen=unknown taps=3" in restart.getMessage()
    with pytest.raises(WatchdogGaveUp):
        rig.ticks(200)
    assert len(events(logs, "game_restart")) == 3
    assert set(game.taps) == {X}


def test_an_unknown_screen_without_the_village_is_left_alone(run, profile):
    other = profile.copy()
    other[600:] = 40
    game = Game(other, 1)
    run(game).ticks(100)
    assert game.taps == []


def test_nothing_is_tapped_when_the_window_is_gone_on_the_second_look(run, profile):
    class Closing(Game):
        def screenshot(self):
            if self.looks >= 6:  # the look right before the tap
                self.needs = 0
            return super().screenshot()

    game = Closing(profile, 1)
    run(game).ticks(20)
    assert game.taps == []


def test_a_locked_session_is_no_failure(run, profile, logs):
    class Locked(Game):
        def tap(self, point):
            raise SessionLocked("locked")

    rig = run(Locked(profile, 1))
    rig.ticks(6)
    assert "routine_interrupted" in logs.text


def test_farming_goes_on_after_the_case_of_27_12(run, profile, logs):
    """The attack ends on the profile; the main loop closes it and the next attack comes."""
    game = Game(profile, 0)
    reason = "button 'attack' cannot be tapped (screen: unknown)"
    lost = AttackResult(AttackStatus.ABORTED, reason, home=False, left_on=Screen.UNKNOWN)
    made = Attacks(lost, AttackResult(AttackStatus.DONE, home=True, committed=True))

    def attack(device):
        result = made(device)
        game.needs = 1 if result is lost else 0
        return result

    farms = []

    def wrap(_village):
        classifier = Quick()
        farms.append(Farm(farm_cfg(min_interval_s=20), 3.0, idle, attack, classifier))
        return farms[0].handle

    rig = run(game, farm=wrap)
    rig.ticks(12)
    assert game.taps == [X] and len(made.devices) == 1 and farms[0].stopped is None
    rig.ticks(int(AWAY_WAITS_S[0] / 2))
    assert len(made.devices) == 2 and farms[0].results[-1].status is AttackStatus.DONE
    assert game.taps == [X] and "farm_stopped" not in logs.text
