"""A wall tap that selects nothing at all (live 17.12.: w5 on grass, cause unknown)."""

import logging

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot.upgrade import UpgradeStatus, WallCursor
from cocbot.upgrade_cursor import MISSES_DEAD

MISSED = "wall w1: the tap selected nothing"


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config)


def run(cfg, game, **kwargs):
    upgrade = rig.make(cfg, game, FakeClock(), frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


def _grass_game() -> rig.Game:
    # The game reacts to no wall point: the tap lands on plain village.
    return rig.Game(walls={})


def test_a_first_miss_skips_saves_the_frame_and_keeps_the_point(cfg, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    game = _grass_game()
    cursor = WallCursor(("w1",))
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, MISSED)
    # Nothing is selected: no deselect tap.
    assert game.taps == [rig.WALL_POINT]
    assert result.taps.count("deselect") == 0
    assert ("capture", "upgrade_no_selection") in game.actions
    assert cursor.dead == set()
    assert cursor.order() == ["w1"]
    assert cursor.misses == {"w1": 1}
    assert "event=upgrade_wall_missed wall=w1 dead=False" in caplog.text
    assert game.state == "home"


def test_a_second_miss_of_the_same_point_kills_it_for_the_run(cfg):
    game = _grass_game()
    cursor = WallCursor(("w1",))
    for _ in range(MISSES_DEAD):
        _, result = run(cfg, game, cursor=cursor)
        assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, MISSED)
    assert cursor.dead == {"w1"}
    assert cursor.order() == []
    assert game.actions.count(("capture", "upgrade_no_selection")) == MISSES_DEAD
    # The next call has no wall point left and taps nothing.
    taps = len(game.taps)
    _, result = run(cfg, game, cursor=cursor)
    assert result.status is UpgradeStatus.SKIPPED
    assert len(game.taps) == taps


def test_misses_of_other_points_do_not_add_up():
    cursor = WallCursor(("a", "b"))
    assert cursor.miss("a") is False
    assert cursor.miss("b") is False
    assert cursor.dead == set()
    assert cursor.miss("a") is True
    assert cursor.order() == ["b"]


def test_a_building_selected_instead_of_a_wall_is_still_aborted(cfg):
    game = rig.Game(frames={"selected": lambda: rig.selected(bar="bar_s5x18")})
    cursor = WallCursor(("w1",))
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "wall w1: the tap selected no wall",
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert cursor.dead == {"w1"}
    assert cursor.misses == {}
    assert ("capture", "upgrade_no_selection") not in game.actions


def test_a_bar_that_shows_late_is_deselected_and_aborted_as_before(cfg):
    looks = {"selected": 0}

    def late():
        looks["selected"] += 1
        # The look right after the tap shows nothing selected, the deselect's the bar.
        return rig.home() if looks["selected"] == 1 else rig.selected(bar="bar_s5x18")

    game = rig.Game(frames={"selected": late})
    cursor = WallCursor(("w1",))
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "wall w1: the tap selected no wall",
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert ("capture", "upgrade_no_selection") in game.actions
    assert cursor.dead == {"w1"}
    assert cursor.misses == {}
