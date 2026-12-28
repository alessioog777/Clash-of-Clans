"""A swipe over the builder list that the busy game took for a tap (live 28.12., run 204): the
upgrade dialog of the row lay over the list, and no wall was bought for the rest of the run."""

from dataclasses import dataclass

import menu_long_game as long
import pytest
import upgrade_rig as ur
from test_upgrade_menu_long import live_call
from test_upgrade_menu_walls_only import each_frame_read_once  # noqa: F401 - a fixture

from cocbot.upgrade_layout import DIALOG_X_POINT
from cocbot.upgrade_result import UpgradeStatus


@dataclass
class Clumsy(long.LongGame):
    """The swipes numbered in ``slips`` open the dialog of a building instead of paging; the
    first ``deaf`` taps on its X do nothing."""

    slips: tuple[int, ...] = ()
    deaf: int = 0
    swipes: int = 0
    open: bool = False

    def frame(self):
        return self.stamp(ur.dialog()) if self.open else super().frame()

    def swipe(self, start, end, duration_ms=300):
        self.swipes += 1
        if self.swipes in self.slips:
            self.actions.append(("swipe", start, end, duration_ms))
            self.open = True
        else:
            super().swipe(start, end, duration_ms)

    def tap(self, point):
        if not self.open:
            super().tap(point)
            return
        self.actions.append(("tap", point))
        if point != DIALOG_X_POINT:
            self.strays.append(("dialog", point))
        elif self.deaf:
            self.deaf -= 1
        else:
            self.open = False


@pytest.mark.parametrize("slips", [(1,), (4,), (2, 5)], ids=str)
def test_the_dialog_is_closed_and_the_walls_are_bought(window_config, slips):
    game = Clumsy(slips=slips)
    result = live_call(window_config, game, walls=2).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert game.paid == [long.PRICE] * 2 and result.walls == 2
    assert (game.state, game.open, game.strays) == ("home", False, [])


@pytest.mark.parametrize(
    "game", [Clumsy(slips=(1, 2, 3)), Clumsy(slips=(2,), deaf=9)], ids=["often", "deaf"]
)
def test_it_gives_up_without_buying(window_config, game):
    result = live_call(window_config, game, walls=2).run()
    assert result.status is UpgradeStatus.STUCK and "upgrade_dialog" in result.reason
    assert game.paid == [] and game.strays == []
