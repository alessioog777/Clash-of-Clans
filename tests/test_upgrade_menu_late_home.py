"""A wall call whose bar did not match and that did not get home at once (live 21.12.
21:48: the wall stayed selected, ``menu_stopped`` for the whole run): when the plain
village shows after all (a look, no input) the call is a free abort, backed off; when it
does not, the call stays not_home and the menu stops as before."""

from dataclasses import dataclass
from types import SimpleNamespace

import menu_wall_game as wg
from test_upgrade_menu_flow import captures, flow
from test_upgrade_menu_run import MenuCalls, menu_cfg
from test_upgrade_menu_walls import bar_taps, walls_config, walls_only
from test_upgrade_run import cfg

from cocbot.state import GameState, Resources
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_run import FREE_ABORT_WAITS_S, MenuScheduler
from cocbot.upgrade_result import UpgradeStatus


@dataclass
class LateGame(wg.WallGame):
    """The grass tap does not deselect at once: the wall goes ``late`` looks later
    (never with ``late`` None)."""

    late: int | None = 2
    grass_tapped: bool = False

    def tap(self, point):
        if self.state == "selected" and not self.zoomed and point == wg.mg._grass():
            self.actions.append(("tap", point))
            self.grass_tapped = True
            return
        super().tap(point)

    def screenshot(self):
        if self.grass_tapped and self.late is not None:
            if self.late <= 0:
                self.state, self.tapped = "home", None
            self.late -= 1
        return super().screenshot()


def mismatch(window_config, game):
    # The real chooser takes the lowest level (badge 10): the bar shows level 10, not 9.
    config = walls_config(window_config)
    return flow(config, game, chooser=walls_only(config)).run()


def test_a_village_home_after_all_makes_the_mismatch_a_free_abort(window_config, caplog):
    game = LateGame(gold=600_000, late=2)
    with caplog.at_level("INFO", logger="cocbot.upgrade"):
        result = mismatch(window_config, game)
    assert result.status is UpgradeStatus.ABORTED and result.free_abort
    assert result.reason.startswith("wall bar: banner_level 10 not 9; after the deselect")
    assert result.reason.endswith("; home after all")
    assert "event=menu_home_after_all" in caplog.text
    assert bar_taps(game) == [] and CONFIRM_POINT not in game.taps
    assert captures(game) == ["menu_wall_bar", "menu_not_home"]
    assert (game.state, game.gold) == ("home", 600_000)


def test_a_village_that_stays_selected_is_still_not_home(window_config):
    game = LateGame(gold=600_000, late=None)
    result = mismatch(window_config, game)
    assert result.status is UpgradeStatus.NOT_HOME and not result.free_abort
    assert not result.reason.endswith("home after all")
    assert game.state == "selected"


def test_the_scheduler_backs_off_after_a_late_home_and_stops_after_a_real_not_home(
    window_config,
):
    late = mismatch(window_config, LateGame(gold=600_000, late=2))
    stays = mismatch(window_config, LateGame(gold=600_000, late=None))
    menu = MenuScheduler(menu_cfg(cfg(window_config)), MenuCalls(late, stays), min_interval_s=60)

    def ctx(now):
        return SimpleNamespace(now=now, device=None, state=GameState(resources=Resources()))

    menu.step(ctx(0.0))
    assert (menu.stopped, menu.free_aborts, menu.resume_at) == (None, 1, FREE_ABORT_WAITS_S[0])
    assert menu.not_now(ctx(60.0)) == "menu_backoff"
    menu.step(ctx(FREE_ABORT_WAITS_S[0]))
    assert menu.stopped is not None and "not_home" in menu.stopped
