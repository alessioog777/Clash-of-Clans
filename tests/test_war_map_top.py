"""On the Battle Day the enemy map opens at the "Recommended target", not at its top, where the
places of the first bases are known."""

import pytest
from test_war_jobs import desk as desk
from war_team_game import TeamGame

from cocbot.war_files import TargetCode
from cocbot.war_layout import MAP_SWIPE
from cocbot.war_tap import MAP_SWIPES


@pytest.mark.parametrize(("below", "drags"), [(0, 0), (1, 1), (2, 2)])
def test_the_map_is_dragged_to_its_top_first(desk, below, drags):
    desk.seed(header="battle")
    game = TeamGame(header="battle", below_top=below)
    assert desk.target(game, 6) is TargetCode.FOUND and game.place == "village"
    assert game.swipes.count(MAP_SWIPE) == drags


def test_a_map_that_does_not_move_ends_it(desk):
    desk.seed(header="battle")
    game = TeamGame(header="battle", below_top=3, fault="stuck_map")
    assert desk.target(game, 6) is TargetCode.UNKNOWN_SCREEN and game.place == "village"
    assert game.swipes.count(MAP_SWIPE) == MAP_SWIPES
