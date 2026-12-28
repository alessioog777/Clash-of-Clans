"""The list of the last town hall has no town hall row (live 28.12.: 55 rows on 14 pages, "no
town hall at the end"), so no building was ever chosen there. Its end is proven otherwise."""

from dataclasses import dataclass, field, replace

import menu_long_game as long
import menu_rig as rig
import pytest
from test_upgrade_menu_long import live_call
from test_upgrade_menu_walls_only import each_frame_read_once  # noqa: F401 - a fixture

from cocbot.upgrade_menu_flow import PAGE_BUDGET
from cocbot.upgrade_menu_kinds import RETURN_STILLS
from cocbot.upgrade_menu_listing import NO_TOWN_HALL, _nothing_below, at_top
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_result import UpgradeStatus

# Nothing lies below the last row of the second page: here the list ends with it.
NO_HALL = long.LONG[:2]


@dataclass
class Game(long.LongGame):
    """``deaf``: that many swipes do nothing before each one that moves the list; the swipe
    numbered ``lost`` and all after ``dead_after`` do nothing."""

    pages: tuple[str, ...] = NO_HALL
    deaf: int = 0
    lost: int = 0
    dead_after: int = 999
    heard: int = 0
    page_at_end: bool = False
    entered: list[str] = field(default_factory=list)

    def swipe(self, start, end, duration_ms=300):
        self.heard += 1
        lost = self.heard == self.lost or self.heard > self.dead_after
        if lost or self.heard % (self.deaf + 1):
            self.actions.append(("swipe", start, end, duration_ms))
        else:
            super().swipe(start, end, duration_ms)
        if self.heard > self.lost > 0:
            self.page_at_end |= self.page == len(self.pages) - 1

    def _entry(self, point):
        rows = long.rows_of(self.pages[self.page])
        self.entered += [r.name_id for r in rows if r.top + 10 <= point.y < r.top + 28]


def call(window_config, game, hall):
    upgrade = live_call(window_config, game, walls=0, walls_first_when_full=False)
    upgrade._th = hall
    upgrade._on_dialog = lambda row, kind, pay, before: (UpgradeStatus.DONE, row.name_id)
    return upgrade


def test_a_building_is_chosen_from_the_whole_list(window_config):
    game = Game()
    result = call(window_config, game, 19).run()
    assert (result.status, result.complete) == (UpgradeStatus.DONE, True)
    assert game.entered == [result.reason] and game.strays == []
    # Down, the swipes that prove the end, one up and one down again, then up to the row.
    assert 1 + RETURN_STILLS + 2 <= result.taps.count("menu_page") <= 1 + RETURN_STILLS + 3


def test_a_lower_town_hall_still_needs_its_row(window_config):
    game = Game()
    result = call(window_config, game, 12).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert NO_TOWN_HALL in result.reason and game.entered == []


def test_swipes_that_do_nothing_any_more_buy_nothing(window_config):
    game = Game(dead_after=1)
    result = call(window_config, game, 19).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert game.entered == [] and game.state == "home"


@pytest.mark.parametrize("used", range(16, 26))
def test_swallowed_swipes_and_a_used_up_budget_cost_no_purchase(window_config, used):
    # The swipes of the call begin at ``used``: the budget of 26 ends at any of them. The
    # first swipe down after the one back up is swallowed.
    game = Game(lost=1 + RETURN_STILLS + 2)
    upgrade = call(window_config, game, 19)
    upgrade.tapper._used["menu_page"] = used
    result = upgrade.run()
    assert (result.status, result.complete, result.danger) == (UpgradeStatus.DONE, True, False)
    assert game.entered == [result.reason] and game.page_at_end


def test_a_list_longer_than_the_usual_pages_is_read(window_config):
    game = Game(deaf=3, pages=NO_HALL)
    upgrade = call(window_config, game, 19)
    upgrade.tapper._used["menu_page"] = 20
    result = upgrade.run()
    assert result.status in (UpgradeStatus.DONE, UpgradeStatus.NOTHING_ELIGIBLE)
    assert not result.danger and upgrade.tapper.returns >= 1


def test_a_list_with_a_town_hall_row_ends_as_before(window_config):
    game = Game(pages=long.LONG, deaf=2)
    result = call(window_config, game, 19).run()
    assert result.complete and result.taps.count("menu_page") >= PAGE_BUDGET


def test_the_real_first_and_last_page_of_28_12():
    """All six builders busy on top; a locked row, 3 px lower than the others, at the end."""
    top, end = (read_page(rig.panel(f"menu_th19_{name}")) for name in ("busy6", "end"))
    assert at_top(top.rows) and sum(row.in_progress for row in top.rows) == 6
    assert _nothing_below(end.rows)
    # Below a row of the usual height that much room may hide a cut one.
    rows = [*end.rows[:-2], replace(end.rows[-2], top=592), end.rows[-1]]
    assert not _nothing_below(rows)
