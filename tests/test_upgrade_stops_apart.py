"""The wall path and the builder menu stop apart in ``cocbot run --upgrade``; only a
shared danger (``upgrade_danger``) stops both, and a menu call that found the game away
from the village ends the tick (live 19.12.: "Anyone there?")."""

import frames
import menu_game as mg
from test_upgrade_menu_flow import flow, menu_config
from test_upgrade_menu_run import NOTHING, Rig
from test_upgrade_run import Calls

from cocbot.errors import ScreenshotError, UpgradeError
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_danger import shared_danger
from cocbot.upgrade_result import MenuResult

STUCK = UpgradeResult(UpgradeStatus.STUCK, reason="the screen is unknown", taps=("zoom",))
AWAY = MenuResult(UpgradeStatus.SKIPPED, reason="the screen is disconnected", away=True)


def test_only_a_refused_input_is_a_shared_danger():
    assert "the budget" in shared_danger(UpgradeError("the budget of wall is used up"))
    assert shared_danger(ScreenshotError("gone")) is None


def test_a_stuck_wall_call_does_not_stop_the_menu(window_config):
    # The menu waits its retry after NOTHING, so the first tick's wall call is the one.
    rig = Rig(window_config, NOTHING, walls=Calls(STUCK), menu_retry_s=60)
    rig.tick(100.0)
    rig.refill()
    rig.tick(110.0)
    assert len(rig.walls.devices) == 1 and rig.upgrader.stopped is not None
    assert rig.scheduler.stopped is None and rig.upgrader.danger is None
    rig.refill()
    rig.tick(500.0)
    assert len(rig.menu_calls.devices) == 2
    rig.refill()
    rig.tick(510.0)
    assert len(rig.walls.devices) == 1


def test_a_refused_wall_input_stops_the_menu_too(window_config):
    rig = Rig(window_config, NOTHING, walls=Calls(UpgradeError("forbidden point")))
    rig.tick(100.0)
    rig.refill()
    try:
        rig.tick(110.0)
    except UpgradeError:
        pass
    assert rig.upgrader.danger is not None and "forbidden point" in rig.upgrader.danger
    rig.refill()
    rig.tick(5000.0)
    assert len(rig.menu_calls.devices) == 1


def test_a_refused_menu_input_stops_the_walls_too(window_config):
    refused = MenuResult(
        UpgradeStatus.ABORTED, reason="the budget is used up", taps=("menu_open",), danger=True
    )
    rig = Rig(window_config, refused)
    rig.tick(100.0)
    assert rig.scheduler.stopped is not None and rig.scheduler.danger is not None
    rig.refill()
    rig.tick(1000.0)
    assert rig.walls.devices == []


def test_a_menu_call_that_found_the_game_away_ends_the_tick(window_config):
    rig = Rig(window_config, AWAY, NOTHING, menu_retry_s=60)
    rig.tick(100.0)
    # The frame of the tick is stale: no wall call on it, and nothing stops.
    assert len(rig.menu_calls.devices) == 1 and rig.walls.devices == []
    assert rig.upgrader.stopped is None and rig.scheduler.stopped is None
    rig.tick(110.0)
    assert len(rig.walls.devices) == 1


def test_the_menu_marks_a_call_that_found_the_game_away(window_config):
    game = mg.MenuGame(once=[frames.loading_frame(), frames.loading_frame()])
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.away, result.danger) == (UpgradeStatus.SKIPPED, True, False)
    assert result.reason == "the screen is loading" and game.inputs == []
    # A call on the village is not away.
    assert flow(menu_config(window_config), mg.MenuGame(state="selected")).run().away is False


def test_a_refused_input_escaping_the_menu_call_stops_the_walls_too(window_config):
    # The flow catches an UpgradeError itself; should one escape it, it is still shared.
    rig = Rig(window_config, UpgradeError("the budget of menu_open is used up"))
    try:
        rig.tick(100.0)
    except UpgradeError:
        pass
    assert rig.scheduler.stopped is not None and "the budget" in rig.scheduler.danger
    rig.refill()
    rig.tick(1000.0)
    assert rig.walls.devices == []


def test_another_error_escaping_the_menu_call_stops_only_the_menu(window_config):
    rig = Rig(window_config, ScreenshotError("gone"), menu_retry_s=60)
    try:
        rig.tick(100.0)
    except ScreenshotError:
        pass
    assert rig.scheduler.stopped is not None and rig.scheduler.danger is None
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.walls.devices) == 1
