"""The result of an attack on the own village: known at 16:10 and at 16:9, left with "Return
Home" and nothing else, and no reason for any routine to stop."""

import logging

import battle_frames
import cv2
import frames
import numpy as np
import pytest
from fakes import FakeDevice
from frames import DATA_DIR, shipped_classifier
from night_game import NightGame, make_hand, make_travel
from supervisor_rig import Rig, events
from test_farm import Attacks, Harness, farm_cfg, messages
from test_farm_backoff import done
from war_game import WarGame, map_frame, results_frame
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import scaled, war_look
from cocbot.attack import AttackResult, AttackStatus
from cocbot.farm import CONNECTION_WAIT_S
from cocbot.farm_results import connection_lost
from cocbot.geometry import Point, Size
from cocbot.handlers import build_registry
from cocbot.images import read_image
from cocbot.night_result import STOPS, NightEnd, NightStatus
from cocbot.screen_groups import TRANSIENT_SCREENS, UNATTENDED_SCREENS
from cocbot.silent_call import AWAY_SCREENS
from cocbot.state import Screen
from cocbot.upgrade_tap import OVERLAYS
from cocbot.watchdog import Action
from cocbot.wide_pick import ATTACKED_HOME, pick, seen
from cocbot.wide_view import View

# By hand: the button in the 16:10 picture and in the one of 1613x907.
BUTTON = (17, 625, 130, 737)
WIDE_BUTTON = (21, 755, 157, 890)
WAYS = {"linear": cv2.INTER_LINEAR, "area": cv2.INTER_AREA, "cubic": cv2.INTER_CUBIC}


def on(point, box, grow=1.0):
    x0, y0, x1, y1 = (n * grow for n in box)
    return x0 + 20 < point.x < x1 - 20 and y0 + 20 < point.y < y1 - 20


def shows(frame):
    return shipped_classifier().shows(frame, {Screen.ATTACKED})


# -- the page is known ----------------------------------------------------------------------------


def test_the_page_is_known_at_16_10():
    seen_now = shipped_classifier().classify(frames.attacked_frame())
    assert seen_now.screen is Screen.ATTACKED and on(seen_now.tap, BUTTON)


@pytest.mark.parametrize("height", [675, 900, 1050])
def test_the_page_is_known_in_a_window_of_another_size(height):
    size = (height * 8 // 5, height)
    other = cv2.resize(frames.attacked_frame(), size, interpolation=cv2.INTER_AREA)
    with scaled.reading_scaled():
        found = shipped_classifier().classify(
            cv2.resize(other, (1200, 750), interpolation=cv2.INTER_AREA)
        )
    assert found.screen is Screen.ATTACKED and on(found.tap, BUTTON)


def test_the_page_of_the_wide_picture_put_together_as_at_16_10():
    """Another village, by day. Not a real 16:10 picture: the left strip and the middle of the
    16:9 one, where the game draws them at 16:10."""
    wide = cv2.resize(wide_picture("attacked"), (1334, 750), interpolation=cv2.INTER_AREA)
    frame = wide[:, 67:1267].copy()
    frame[610:, :146] = wide[610:, :146]
    found = shipped_classifier().classify(frame)
    assert found.screen is Screen.ATTACKED and on(found.tap, BUTTON)


@pytest.mark.parametrize("way", WAYS.values(), ids=WAYS)
@pytest.mark.parametrize(
    "size", [TAKEN, Size(1653, 930), Size(1366, 768), Size(1261, 709), SMALL], ids=str
)
def test_the_button_is_tapped_in_a_16_9_window(window_config, size, way):
    game = WideGame(window_config, wide_picture("attacked", size, way))
    found = shipped_classifier().classify(game.device.screenshot())
    assert game.layout == "attacked" and found.screen is Screen.ATTACKED
    assert on(game.tapped(found.tap), WIDE_BUTTON, size.height / TAKEN.height)


def test_the_button_is_found_in_a_window_larger_than_the_bot_leaves_it():
    """1903x1070: the bot makes such a window smaller before it looks, so no fake window."""
    picture = wide_picture("attacked", Size(1903, 1070))
    view = View(pick(picture), Size(1903, 1070))
    with scaled.reading_wide():
        found = shipped_classifier().classify(view.frame(picture))
    assert view.layout.name == "attacked" and found.screen is Screen.ATTACKED
    assert on(view.target(found.tap), WIDE_BUTTON, 1070 / 907)


# -- and nothing else is taken for it -------------------------------------------------------------


@pytest.mark.parametrize(
    "build",
    [
        results_frame,
        lambda: map_frame(False),
        lambda: map_frame(True),
        WarGame(place="strange").screenshot,
        battle_frames.result_frame,
        frames.village_frame,
        frames.welcome_frame,
        frames.lost_frame,
    ],
)
def test_the_war_and_a_battle_are_not_this_page(build):
    assert not shows(build())


def test_this_page_is_no_screen_of_the_war():
    for frame in (frames.attacked_frame(), None):
        with scaled.reading_scaled(frame is None):
            if frame is None:
                picture = wide_picture("attacked")
                frame = View(pick(picture), TAKEN).frame(picture)
            assert war_look.war_look(frame) is None
            assert war_look.return_home(frame) is None and war_look.war_button(frame) is None


def test_the_button_needs_the_words_and_light():
    frame = frames.attacked_frame()
    bare = frame.copy()
    bare[440:472, 520:680] = frame[400:432, 520:680]
    assert not shows(bare)
    assert not shows((frame * 0.6).astype(np.uint8))


def test_no_other_picture_of_the_tests_is_this_page():
    others = [
        image
        for path in sorted(DATA_DIR.rglob("*"))
        if path.suffix in {".png", ".jpg", ".webp"} and path.stem != "attacked"
        and (image := read_image(path)) is not None and image.shape == (750, 1200, 3)
    ]  # fmt: skip
    assert not any(shows(image) for image in others)


@pytest.mark.parametrize("size", [TAKEN, SMALL], ids=str)
def test_the_mark_is_on_no_other_wide_picture(size):
    """So the layout of none of them has changed."""
    names = {path.stem for path in (DATA_DIR / "wide").iterdir()} - {"attacked", "clouds_button"}
    assert len(names) >= 25
    for name in sorted(names):
        score, light = seen(wide_picture(name, size), ATTACKED_HOME)
        assert score < ATTACKED_HOME.score - 0.02, (name, score, light)


@pytest.mark.parametrize("size", [TAKEN, SMALL], ids=str)
def test_the_same_button_on_the_clouds_is_not_the_page(window_config, size):
    """While an opponent is searched: the button is faded in, the words are missing."""
    game = WideGame(window_config, wide_picture("clouds_button", size))
    frame = game.device.screenshot()
    assert shipped_classifier().classify(frame).screen is Screen.ATTACK_SEARCH
    assert not shows(frame)


# -- the main loop leaves it ----------------------------------------------------------------------


@pytest.fixture
def rig(window_config, clock):
    def build(pictures):
        classifier = shipped_classifier()
        registry = build_registry(window_config, classifier, sleep=clock.sleep)
        made = Rig(
            window_config, clock, frames=pictures, classifier=classifier, registry=registry,
            size=frames.SIZE,
        )  # fmt: skip
        made.supervisor.startup()
        return made

    return build


def taps(device: FakeDevice) -> list[Point]:
    return [action[1] for action in device.actions if action[0] == "tap"]


def test_the_page_is_left_with_one_tap(rig, supervisor_logs):
    page = frames.attacked_frame()
    r = rig([page, page, frames.village_frame(1)])
    r.ticks(1)
    (tap,) = taps(r.device)
    assert on(tap, BUTTON)
    assert "screen=attacked" in events(supervisor_logs, "dialog_tap")[0].getMessage()
    r.ticks(1)
    assert r.supervisor.state.screen is Screen.VILLAGE and len(taps(r.device)) == 1


def test_no_tap_when_the_page_is_gone_on_the_second_look(rig, supervisor_logs):
    """The village has its attack button where this page has "Return Home"."""
    r = rig([frames.attacked_frame(), frames.village_frame(1)])
    r.ticks(1)
    assert taps(r.device) == []
    assert "now=village" in events(supervisor_logs, "dialog_gone")[0].getMessage()


def test_a_page_that_stays_gets_three_taps_and_then_a_restart(rig, supervisor_logs):
    page = frames.attacked_frame()
    other = page.copy()
    other[0, 0] = 255  # not frozen
    r = rig([page, other, other] * 40)
    assert r.ticks(23) == [Action.NONE] * 23
    assert len(taps(r.device)) == 3 and not events(supervisor_logs, "game_restart")
    r.ticks(1)
    (restart,) = events(supervisor_logs, "game_restart")
    assert "screen=attacked taps=3" in restart.getMessage()


# -- no routine is switched off by it -------------------------------------------------------------


def test_the_page_counts_as_a_window_the_main_loop_closes():
    assert Screen.ATTACKED in OVERLAYS & AWAY_SCREENS & set(TRANSIENT_SCREENS)
    assert Screen.ATTACKED not in UNATTENDED_SCREENS


@pytest.fixture
def farm_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def cut_off(**more):
    reason = "the game is not on the home village (screen: attacked)"
    return AttackResult(AttackStatus.ABORTED, reason, left_on=Screen.ATTACKED, **more)


def test_a_battle_cut_off_by_a_reload_does_not_stop_farming():
    """Connection lost in the battle, "Try again", and the game comes back with this page."""
    assert connection_lost(cut_off(committed=True, reconnected=True))
    assert not connection_lost(cut_off(committed=True))


def test_farming_goes_on_after_the_page_came_before_a_battle(farm_logs):
    h = Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(cut_off(), done()))
    h.tick(100.0)
    assert h.farm.stopped is None and h.attacked == 1
    assert len(messages(farm_logs, "farm_attacked")) == 1
    h.tick(100.0 + CONNECTION_WAIT_S)
    assert h.attacked == 2 and h.farm.stopped is None


def test_a_battle_that_ends_on_the_page_is_no_harmless_end(farm_logs):
    h = Harness(farm_cfg(min_interval_s=0), Attacks(cut_off(committed=True)))
    h.tick(100.0)
    assert h.farm.stopped is not None


def test_a_night_trip_is_only_put_off():
    game = NightGame()
    game.screenshot = frames.attacked_frame
    travel = make_travel(make_hand(game), problem="the screen is attacked")
    with pytest.raises(NightEnd) as end:
        travel.go()
    assert end.value.status is NightStatus.SKIPPED and NightStatus.SKIPPED not in STOPS
