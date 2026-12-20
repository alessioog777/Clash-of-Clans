"""A wall call that sent no input does not stop upgrading while the game is on a screen
the supervisor handles, wherever in the call it met it (live 19.12.: "Anyone there?")."""

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock
from test_upgrade_run import Calls, Harness, Screens, cfg

from cocbot.silent_call import AWAY_SCREENS
from cocbot.state import Screen
from cocbot.upgrade import UpgradeResult, UpgradeStatus


def _real_call(window_config, maker) -> tuple[rig.Game, UpgradeResult]:
    game = rig.Game(frames={"home": maker})
    upgrade = rig.make(
        rig.upgrade_config(window_config), game, FakeClock(), frames.shipped_classifier()
    )
    return game, upgrade.run()


def _home_then(away, looks: int):
    seen = {"n": 0}

    def maker():
        seen["n"] += 1
        return rig.home(0, rig.CAPACITY, view="zo2") if seen["n"] <= looks else away()

    return maker


def test_the_screens_the_supervisor_handles_are_away():
    assert {Screen.DISCONNECTED, Screen.LOADING, Screen.POPUP} <= AWAY_SCREENS
    assert Screen.UNKNOWN not in AWAY_SCREENS and Screen.VILLAGE not in AWAY_SCREENS


@pytest.mark.parametrize("status", [UpgradeStatus.STUCK, UpgradeStatus.NOT_HOME])
@pytest.mark.parametrize("screen", [Screen.DISCONNECTED, Screen.LOADING, Screen.POPUP])
def test_a_call_without_input_on_an_away_screen_does_not_stop_upgrading(
    window_config, status, screen
):
    result = UpgradeResult(status, reason=f"the screen is {screen.value}, not the village")
    screens = Screens(screen)
    harness = Harness(cfg(window_config), Calls(result), screens)
    harness.tick(100.0)
    assert len(harness.calls.devices) == 1
    assert harness.upgrader.stopped is None
    assert screens.calls == 1
    kept = harness.upgrader.results[-1]
    assert kept.status is UpgradeStatus.SKIPPED
    assert f"no input was sent and the screen is {screen.value}" in kept.reason


@pytest.mark.parametrize("status", [UpgradeStatus.STUCK, UpgradeStatus.NOT_HOME])
@pytest.mark.parametrize("screen", [Screen.UNKNOWN, Screen.VILLAGE])
def test_a_call_without_input_elsewhere_still_stops(window_config, status, screen):
    harness = Harness(cfg(window_config), Calls(UpgradeResult(status)), Screens(screen))
    harness.tick(100.0)
    assert harness.upgrader.stopped is not None
    assert harness.upgrader.results[-1].status is status


@pytest.mark.parametrize("status", [UpgradeStatus.STUCK, UpgradeStatus.NOT_HOME])
def test_a_call_that_sent_input_still_stops_on_an_away_screen(window_config, status):
    result = UpgradeResult(status, taps=("zoom",))
    harness = Harness(cfg(window_config), Calls(result), Screens(Screen.DISCONNECTED))
    harness.tick(100.0)
    assert harness.upgrader.stopped is not None


def test_a_skipped_call_without_input_does_not_look_again_or_stop(window_config):
    screens = Screens(Screen.UNKNOWN)
    result = UpgradeResult(UpgradeStatus.SKIPPED, reason="gold not full")
    harness = Harness(cfg(window_config), Calls(result), screens)
    harness.tick(100.0)
    assert harness.upgrader.stopped is None
    assert screens.calls == 0


@pytest.mark.parametrize(
    ("away", "screen"),
    [(frames.loading_frame, Screen.LOADING), (frames.popup_frame, Screen.POPUP)],
)
@pytest.mark.parametrize("looks", [0, 2, 3])
def test_the_real_call_meeting_the_game_away_before_any_input_goes_on(
    window_config, away, screen, looks
):
    # 0: away at the start's first look (the live case); 2: at the zoom-out's home
    # check; 3: when the first wheel turn would be sent (withheld).
    game, result = _real_call(window_config, _home_then(away, looks))
    assert (result.taps, game.taps, game.wheels) == ((), [], [])
    assert result.status is not UpgradeStatus.SKIPPED
    harness = Harness(cfg(window_config), Calls(result), Screens(screen))
    harness.tick(100.0)
    assert harness.upgrader.stopped is None
    assert harness.upgrader.results[-1].status is UpgradeStatus.SKIPPED
