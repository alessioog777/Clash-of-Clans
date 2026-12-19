"""A wall call that finds the game on a screen the supervisor handles before it sent
any input ends skipped and does not stop upgrading (live 19.12.: "Anyone there?")."""

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock
from test_upgrade_run import Calls, Harness, Screens, cfg

from cocbot.state import Screen
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_away import AWAY_SCREENS, Away, check_away


@pytest.mark.parametrize("screen", [Screen.DISCONNECTED, Screen.LOADING, Screen.POPUP])
def test_a_screen_the_supervisor_handles_before_any_input_is_away(screen):
    assert screen in AWAY_SCREENS
    with pytest.raises(Away, match=f"the screen is {screen.value}, not the village"):
        check_away(screen, [])


def test_an_unknown_screen_or_input_already_sent_is_not_away():
    check_away(Screen.UNKNOWN, [])
    check_away(Screen.DISCONNECTED, ["zoom"])


def test_a_loading_screen_at_the_start_skips_the_call_without_input_or_capture(window_config):
    game = rig.Game(frames={"home": frames.loading_frame})
    upgrade = rig.make(
        rig.upgrade_config(window_config), game, FakeClock(), frames.shipped_classifier()
    )
    result = upgrade.run()
    assert result.status is UpgradeStatus.SKIPPED
    assert "the screen is loading, not the village" in result.reason
    assert (result.taps, game.taps, game.wheels) == ((), [], [])
    assert ("capture", "upgrade_stuck") not in game.actions
    # No end check either: the two looks of the start are all the screenshots.
    assert game.actions.count(("screenshot",)) == 2


def test_a_skipped_call_without_input_does_not_look_again_or_stop_upgrading(window_config):
    reason = "the screen is disconnected, not the village (no input was sent)"
    screens = Screens(Screen.DISCONNECTED)
    harness = Harness(
        cfg(window_config), Calls(UpgradeResult(UpgradeStatus.SKIPPED, reason=reason)), screens
    )
    harness.tick(100.0)
    assert len(harness.calls.devices) == 1
    assert harness.upgrader.stopped is None
    assert screens.calls == 0
