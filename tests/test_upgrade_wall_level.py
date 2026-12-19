"""A wall at its town hall's last level, told by the bar's title, and the builders.

Live 19.12. (run 32, town hall 12): w1 and w2 showed "Wall (Level 13)" (captures/en/wall),
the call tapped the elixir "Upgrade" and only the dialog said the wall needs a higher town
hall: 8 taps and a dialog per wall. The title is read first now: a level at least the
town hall's last wall level (12: 13) gets no button tap. ``bar_en19`` (no names, no chat)
is the bar of that frame, pasted where it showed it.
"""

import logging
from dataclasses import replace

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot.geometry import Point
from cocbot.upgrade import UpgradeStatus, WallCursor
from cocbot.upgrade_config import max_wall_level
from cocbot.upgrade_layout import BANNER_BAND, CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_wall import banner_level

BAR_AT = Point(385, 515)
# The digits "13" of the title in the frame (after "Wall (Level").
DIGITS = (slice(523, 555), slice(610, 700))
W2 = Point(700, 250)
TWO_WALLS = """
frame_size = [1200, 750]
deselect = [941, 419]
[[view_probe]]
template = "upgrade/view_left.png"
at = [195, 438]
[[view_probe]]
template = "upgrade/view_right.png"
at = [905, 420]
[[wall]]
name = "w1"
point = [759, 226]
[[wall]]
name = "w2"
point = [700, 250]
"""


def level13(game: rig.Game | None = None, *, digits: bool = True):
    """The rig's selected wall showing the live bar "Wall (Level 13)" (``digits``: False
    paints the number over, the title is not read)."""
    gold = game.gold if game else rig.CAPACITY
    frame = rig.selected(gold=gold)
    frames.put(frame, frames.data("upgrade/bar_en19.png"), BAR_AT)
    if not digits:
        frame[DIGITS] = frame[DIGITS[0], 600:601]
    return frame


def run(cfg, game, **kwargs):
    upgrade = rig.make(cfg, game, FakeClock(), frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def two_walls(window_config, tmp_path):
    layout = tmp_path / "upgrade.toml"
    layout.write_text(TWO_WALLS, encoding="utf-8")
    cfg = rig.upgrade_config(window_config, after_tap_s=0.2)
    return replace(cfg, upgrade=replace(cfg.upgrade, layout_file=layout))


# -- the title ----------------------------------------------------------------------------


def test_the_live_title_reads_level_13_and_the_older_bars_their_level_10():
    assert banner_level(level13(), BANNER_BAND) == (True, 13)
    assert banner_level(rig.selected(), BANNER_BAND) == (True, 10)
    assert banner_level(level13(digits=False), BANNER_BAND) == (True, None)
    assert banner_level(rig.home(), BANNER_BAND) == (False, None)


def test_the_last_wall_level_of_a_town_hall_comes_from_the_game_data():
    assert [max_wall_level(th) for th in (9, 10, 11, 12, 13)] == [10, 11, 12, 13, 14]


# -- the flow ----------------------------------------------------------------------------


def test_a_wall_at_the_last_level_by_its_title_gets_no_button_tap(cfg, logs):
    game = rig.Game()
    game.frames["selected"] = lambda: level13(game)
    upgrade, result = run(cfg, game, wall="w1")
    assert result.status is UpgradeStatus.SKIPPED
    assert result.reason == "wall w1 is at level 13, the town hall's last"
    # The wall tap and the deselect: no button, no dialog.
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert result.taps == ("zoom",) * 4 + ("wall", "deselect")
    assert (result.maxed, game.state, game.gold) == (1, "home", rig.CAPACITY)
    assert "w1" in upgrade.cursor.dead and not result.no_button
    assert "event=upgrade_wall_maxed wall=w1 level=13 source=title" in logs.text


def test_a_higher_town_hall_lets_the_same_wall_go_to_its_button(window_config):
    cfg = rig.upgrade_config(window_config, town_hall_level=13)
    game = rig.Game()
    game.frames["selected"] = lambda: level13(game)
    _, result = run(cfg, game, wall="w1")
    assert rig.GOLD_BUTTON in game.taps and result.maxed == 0
    assert "upgrade_button" in result.taps


def test_an_unread_title_leaves_it_to_the_dialog(cfg):
    game = rig.Game(frames={"dialog": lambda: rig.dialog(lower="dialog_lower_hall13")})
    game.frames["selected"] = lambda: level13(game, digits=False)
    upgrade, result = run(cfg, game, wall="w1")
    assert "higher town hall" in result.reason
    assert rig.GOLD_BUTTON in game.taps and DIALOG_X_POINT in game.taps
    assert CONFIRM_POINT not in game.taps
    assert result.maxed == 1 and "w1" in upgrade.cursor.dead


def test_two_maxed_walls_in_one_call_then_no_point_is_left(window_config, tmp_path):
    cfg = two_walls(window_config, tmp_path)
    game = rig.Game(walls={rig.WALL_POINT: "w1", W2: "w2"})
    game.frames["selected"] = lambda: level13(game)
    cursor = WallCursor(("w1", "w2"))
    _, result = run(cfg, game, cursor=cursor)
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT, W2, rig.DESELECT_POINT]
    assert (result.status, result.maxed, cursor.dead) == (UpgradeStatus.SKIPPED, 2, {"w1", "w2"})
    assert result.reason == "wall w2 is at level 13, the town hall's last"
    # The next call has no point left: no wheel turn, no tap (only the end check looks).
    game.actions.clear()
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, game.actions) == (UpgradeStatus.SKIPPED, [("screenshot",)])
    assert result.reason == "no wall point is left (no button or maxed)"


def test_a_maxed_wall_then_a_lower_one_is_paid_in_the_same_call(window_config, tmp_path):
    cfg = two_walls(window_config, tmp_path)
    game = rig.Game(walls={rig.WALL_POINT: "w1", W2: "w2"})
    game.frames["selected"] = lambda: (
        level13(game) if game.selected_wall == "w1" else rig.selected(gold=game.gold)
    )
    _, result = run(cfg, game, cursor=WallCursor(("w1", "w2")))
    assert (result.status, result.wall, result.maxed) == (UpgradeStatus.DONE, "w2", 1)
    assert game.gold == rig.CAPACITY - rig.PRICE


# -- the builders ------------------------------------------------------------------------


def test_no_free_builder_left_by_the_menu_gets_no_input(cfg):
    game = rig.Game()
    _, result = run(cfg, game, free_builders=0)
    assert result.status is UpgradeStatus.SKIPPED
    assert result.reason == "no free builder (the menu's purchase took the last one)"
    assert (game.taps, game.wheels) == ([], [])


def test_a_free_builder_left_by_the_menu_lets_the_wall_be_paid(cfg):
    game = rig.Game()
    _, result = run(cfg, game, free_builders=1)
    assert result.status is UpgradeStatus.DONE
