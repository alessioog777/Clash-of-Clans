"""The zoom-out of ``cocbot upgrade`` on the offline rig: from any zoom, after a reload,
with a wheel the game does not take, on a dry run."""

import logging

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot.handlers import DryRunDevice
from cocbot.upgrade import UpgradeStatus
from cocbot.upgrade_layout import CONFIRM_POINT


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config)


@pytest.fixture
def upgrade_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def run(cfg, game, **kwargs):
    upgrade = rig.make(cfg, game, FakeClock(), frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


# -- the zoom-out --------------------------------------------------------------------------


@pytest.mark.parametrize("zoom", [0, 1, 4, 10])
def test_the_village_is_zoomed_out_from_any_zoom_and_stays_zoomed_out(cfg, zoom):
    game = rig.Game(zoom=zoom)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.wheels == [-10, 1, -2, -2]
    assert game.taps[0] == rig.WALL_POINT
    assert (game.zoom, game.state) == (0, "home")


def test_after_a_reload_the_points_are_mapped_onto_the_view_the_wheel_reached(cfg):
    game = rig.Game(view="zr", zoom=3)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.taps == [
        rig.at("zr", rig.WALL_POINT),
        rig.GOLD_BUTTON,
        CONFIRM_POINT,
        rig.at("zr", rig.DESELECT_POINT),
    ]
    assert game.taps[0] == frames.Point(766, 248)


def test_a_wheel_the_game_does_not_take_ends_the_call_without_a_tap(cfg):
    game = rig.Game(zoom=3, wheel_ignored=True)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "a turn of the mouse wheel (+1) did not move the view",
    )
    assert game.wheels == [-10, 1]
    assert game.taps == []


def test_a_village_ten_notches_do_not_zoom_out_gets_no_tap(cfg):
    game = rig.Game(zoom=12, max_zoom=12)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "the wheel did not bring the view back to where -10 left it",
    )
    assert game.wheels == [-10, 1, -2]
    assert game.taps == []


def test_a_zoomed_out_view_the_probes_do_not_find_gets_no_tap(cfg):
    game = rig.Game(view="zin1")
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "the view is not the zoomed-out village",
    )
    assert game.wheels == [-10, 1, -2, -2]
    assert game.taps == []


def test_a_selected_building_gets_no_wheel_turn(cfg):
    game = rig.Game(state="selected")
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.NOT_HOME,
        "a wall is selected; a wall is still selected",
    )
    assert (game.taps, game.wheels) == ([], [])


def test_a_dry_run_on_a_zoomed_in_village_logs_the_turns_and_taps_nothing(cfg, upgrade_logs):
    game = rig.Game(zoom=3)
    _, result = run(cfg, DryRunDevice(game))
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "the view is not the zoomed-out village",
    )
    assert (game.taps, game.wheels, game.zoom) == ([], [], 3)
    assert upgrade_logs.text.count("upgrade_would_wheel") == 4
