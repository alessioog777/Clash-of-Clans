"""Rows that open a "Supercharge ..." or "... (Locked)" window (25.12., town hall 19): the
window is closed by its X, counted against the row, and the menu goes on; a window never
seen still ends the call stuck. ``window_<name>_top`` / ``_low`` are the title line with the
X and the buttons of the two recorded windows (16 levels a channel)."""

import logging

import frames
import menu_game as mg
import pytest
import upgrade_rig as ur
from test_upgrade_menu_backoff import ctx
from test_upgrade_menu_flow import captures, flow, king_config

from cocbot import upgrade_menu_flow, upgrade_menu_tap
from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.upgrade_dialog_refused import MAX_DIALOG_MISSES, refused_window, refused_x
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_run import FREE_ABORT_WAITS_S, MAX_FREE_ABORTS, MenuScheduler
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_priority import PriorityChooser, PriorityTable
from cocbot.upgrade_result import GOES_ON, MenuResult, UpgradeStatus

WINDOWS = {"monolith": "supercharge", "firecracker": "locked"}
KING, TOWER = "barbarian_king", "archer_tower"
PAGES = {}


@pytest.fixture(autouse=True)
def read_once(monkeypatch):
    """``read_page`` (0.6 s, a pure function of the panel) once for each different panel."""

    def read(frame):
        panel = frame[:, 808:].tobytes()
        if panel not in PAGES:
            PAGES[panel] = read_page(frame)
        return PAGES[panel]

    for module in (upgrade_menu_flow, upgrade_menu_tap, mg):
        monkeypatch.setattr(module, "read_page", read)


def window(name: str, *, x: bool = True, title: bool = True):
    frame = frames.village_frame(0)
    frames.put(frame, frames.data(f"upgrade/window_{name}_top.png"), Point(56, 20))
    frames.put(frame, frames.data(f"upgrade/window_{name}_low.png"), Point(555, 505))
    if not x:
        frame[25:92, 1075:1147] = 60
    if not title:
        frame[34:72, 280:920] = 60
    return frame


class WindowGame(mg.MenuGame):
    """The rows in ``opens`` open that frame instead of their dialog; its X leads back to
    the menu, any other tap on it is a stray."""

    def __init__(self, opens, **kwargs):
        super().__init__(**kwargs)
        self.opens = opens

    def frame(self):
        if self.state == "dialog" and self.tapped in self.opens:
            return self.stamp(self.opens[self.tapped].copy())
        return super().frame()

    def _confirm(self):
        if self.tapped in self.opens:
            self.strays.append(("confirm", self.tapped))
        else:
            super()._confirm()


def chooser(config, *items):
    groups = {"heroes": (KING,), "defense": (TOWER,)}
    groups = {name: members for name, members in groups.items() if members[0] in items}
    return PriorityChooser(PriorityTable(tuple(groups), groups), config.upgrade.menu, game_caps())


# -- the windows -------------------------------------------------------------------------


@pytest.mark.parametrize("name", WINDOWS)
def test_the_windows_are_told_by_their_title_and_their_x(name):
    classify = frames.shipped_classifier().classify
    frame = window(name)
    assert classify(frame).screen is Screen.UNKNOWN
    assert (refused_window(frame), refused_x(frame)) == (WINDOWS[name], DIALOG_X_POINT)
    # Neither alone is enough, nor a window that is dimmed by another over it.
    for other in (window(name, x=False), window(name, title=False), frame // 2):
        assert (refused_window(other), refused_x(other)) == ("", None)


def test_no_other_screen_is_such_a_window():
    shown = [ur.home(gold=None), ur.unknown(), ur.dialog()]
    shown += [ur.dialog(lower=low, title=title) for low, title, _, _ in mg.DIALOGS.values()]
    assert [refused_window(frame) for frame in shown] == [""] * len(shown)


@pytest.mark.parametrize("frame", [ur.unknown(), window("monolith", title=False), ur.dialog()])
def test_the_x_is_tapped_on_such_a_window_only(frame):
    game = WindowGame({KING: frame}, state="dialog", tapped=KING)
    tapper = MenuTapper(game, frames.shipped_classifier(), lambda: 0.0)
    assert not tapper.close_refused().sent and game.taps == []


# -- through the flow --------------------------------------------------------------------


@pytest.mark.parametrize("name", WINDOWS)
def test_such_a_window_is_closed_by_its_x_and_counted(window_config, name):
    game = WindowGame({KING: window(name)})
    upgrade = flow(king_config(window_config), game)
    result = upgrade.run()
    reason = f"dialog check window {WINDOWS[name]}"
    assert (result.status, result.reason) == (UpgradeStatus.ABORTED, reason)
    assert result.free_abort and not result.danger and result.spent == 0
    assert result.taps.count("menu_refused_x") == 1 and DIALOG_X_POINT in game.taps
    assert CONFIRM_POINT not in game.taps
    assert (game.state, game.strays, game.dark) == ("home", [], mg.DARK)
    assert captures(game) == [f"menu_dialog_window_{WINDOWS[name]}"]
    assert [item for item, _ in upgrade._chooser._dialog_misses] == [KING]


@pytest.mark.parametrize("frame", [ur.unknown(), window("monolith", title=False)])
def test_a_window_never_seen_still_ends_stuck_without_a_tap(window_config, frame):
    game = WindowGame({KING: frame})
    upgrade = flow(king_config(window_config), game)
    result = upgrade.run()
    assert result.status is UpgradeStatus.STUCK and not result.free_abort
    # The last tap is the one on the row.
    assert game.taps[-1].x == 940 and game.state == "dialog"
    assert upgrade._chooser._dialog_misses == []


def test_the_row_is_given_up_and_the_menu_buys_the_next_one(window_config, caplog):
    config = king_config(window_config)
    game = WindowGame({KING: window("monolith")})
    pick = chooser(config, KING, TOWER)
    menu = MenuScheduler(
        config.upgrade.menu,
        lambda device, walls, buildings: flow(config, game, chooser=pick).run(),
        min_interval_s=60,
    )
    now = 0.0
    for wait in (*FREE_ABORT_WAITS_S, 0.0):
        assert menu.not_now(ctx(now)) is None
        menu.step(ctx(now))
        now += wait
    assert [r.status for r in menu.results] == [UpgradeStatus.ABORTED] * 2 + [UpgradeStatus.DONE]
    assert (menu.results[-1].item, menu.stopped, menu.free_aborts) == (TOWER, None, 0)
    assert caplog.text.count("event=menu_row_given_up") == 1
    assert (game.state, game.strays) == ("home", [])


def test_a_call_that_never_chose_tells_of_the_failing_dialogs_too(window_config):
    config = king_config(window_config)
    pick = chooser(config, KING)
    call = flow(config, mg.MenuGame(), chooser=pick)
    assert not call.result(UpgradeStatus.SKIPPED, "no builder").dialogs_failing
    pick.refuse_row(KING, 45)
    assert call.result(UpgradeStatus.SKIPPED, "no builder").dialogs_failing


# -- the misses --------------------------------------------------------------------------


def test_a_purchase_clears_the_misses_of_its_item_only(window_config):
    config = king_config(window_config)
    pick = chooser(config, KING, TOWER)
    level = 45
    pick.refuse_row(KING, level)
    pick.refuse_row(TOWER, 14)
    result = flow(config, mg.MenuGame(), chooser=pick).run()
    assert (result.status, result.item) == (UpgradeStatus.DONE, KING)
    assert pick._dialog_misses == [(TOWER, 14)] and not pick.dialogs_failing


def test_one_warning_when_a_row_is_given_up(window_config, caplog):
    pick = chooser(king_config(window_config), KING)
    for count in range(1, MAX_DIALOG_MISSES + 3):
        pick.refuse_row(KING, 45)
        assert pick.given_up(KING, 45) is (count >= MAX_DIALOG_MISSES)
    given_up = [r for r in caplog.records if "menu_row_given_up" in r.getMessage()]
    assert [r.levelno for r in given_up] == [logging.WARNING]
    assert not pick.given_up(KING, 46) and not pick.given_up(TOWER, 45)


REFUSED = MenuResult(UpgradeStatus.ABORTED, reason="dialog check title", free_abort=True)


def nothing(failing: bool) -> MenuResult:
    return MenuResult(
        UpgradeStatus.NOTHING_ELIGIBLE,
        reason="nothing eligible",
        complete=True,
        dialogs_failing=failing,
    )


@pytest.mark.parametrize("failing", [True, False])
def test_a_list_of_given_up_rows_does_not_hide_the_alarm(window_config, failing):
    skipped = MenuResult(UpgradeStatus.SKIPPED, reason="no builder", dialogs_failing=failing)
    results = iter([REFUSED, REFUSED, nothing(failing), skipped, REFUSED])
    config = king_config(window_config).upgrade.menu
    menu = MenuScheduler(config, lambda *args: next(results), min_interval_s=60)
    now = 0.0
    for _ in range(5):
        now += config.menu_retry_s
        assert menu.not_now(ctx(now)) is None
        menu.step(ctx(now))
    assert menu.free_aborts == (MAX_FREE_ABORTS if failing else 1)
    assert (menu.stopped is not None) is failing


def test_nothing_eligible_after_refused_dialogs_says_so(window_config):
    # The only row is given up: the call reads the list, and its result keeps the count.
    config = king_config(window_config)
    pick = chooser(config, KING)
    game = WindowGame({KING: window("firecracker")})
    results = [flow(config, game, chooser=pick).run() for _ in range(MAX_DIALOG_MISSES + 1)]
    assert [r.status for r in results[:-1]] == [UpgradeStatus.ABORTED] * MAX_DIALOG_MISSES
    assert results[-1].status is UpgradeStatus.NOTHING_ELIGIBLE and results[-1].status in GOES_ON
    assert results[-1].dialogs_failing and game.strays == []
