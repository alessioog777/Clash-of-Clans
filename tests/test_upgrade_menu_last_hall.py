"""The list of the last town hall has no town hall row (live 28.12.: 55 rows on 14 pages, "no
town hall at the end"), so no building was ever chosen there. Its end is proven otherwise."""

from dataclasses import dataclass, field

import menu_long_game as long
import pytest
from test_upgrade_menu_long import live_call
from test_upgrade_menu_walls_only import each_frame_read_once  # noqa: F401 - a fixture

from cocbot.upgrade_menu_flow import PAGE_BUDGET
from cocbot.upgrade_menu_kinds import RETURN_STILLS
from cocbot.upgrade_menu_listing import NO_TOWN_HALL
from cocbot.upgrade_result import UpgradeStatus

# Nothing lies below the last row of the second page: here the list ends with it.
NO_HALL = long.LONG[:2]


@dataclass
class Game(long.LongGame):
    """``deaf``: that many swipes do nothing after each one that moves the list."""

    pages: tuple[str, ...] = NO_HALL
    deaf: int = 0
    heard: int = 0
    entered: list[str] = field(default_factory=list)

    def swipe(self, start, end, duration_ms=300):
        self.heard += 1
        if self.heard % (self.deaf + 1):
            self.actions.append(("swipe", start, end, duration_ms))
        else:
            super().swipe(start, end, duration_ms)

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


@pytest.mark.parametrize("pages", [NO_HALL, long.LONG[:3]], ids=["dead swipes", "a cut row below"])
def test_no_proof_buys_nothing(window_config, pages):
    game = Game(pages=pages)
    upgrade = call(window_config, game, 19)
    if pages is NO_HALL:
        upgrade._moves_back = lambda end: False
    result = upgrade.run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert game.entered == [] and game.state == "home"


def test_a_list_longer_than_the_usual_pages_is_read(window_config):
    game = Game(pages=long.LONG, deaf=2)
    result = call(window_config, game, 19).run()
    assert result.complete and result.taps.count("menu_page") >= PAGE_BUDGET
