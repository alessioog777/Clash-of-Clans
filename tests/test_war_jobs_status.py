"""What ``cocbot war`` leaves behind about the war itself (``war_status``)."""

import pytest
from test_war_jobs import NOW, Desk
from war_team_game import TeamGame

from cocbot.war_files import ListPhase
from cocbot.war_status import Part, WarNow, WarState, read_now


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return Desk(tmp_path, monkeypatch)


def test_what_the_map_said_is_kept_for_the_panel(desk):
    desk.list(header="battle")
    now = read_now(desk.directory)
    assert (now.at, now.state, now.part) == (NOW, WarState.BATTLE, Part.WATCHING)
    assert now.left_s == (23 * 60 + 48) * 60 and now.attacks_left is None
    # A visit that saw no map says nothing new.
    desk.now += 100
    assert desk.run(TeamGame(button=False), "--list") == 1
    assert read_now(desk.directory) == now
    desk.list(header="ended")
    assert read_now(desk.directory) == WarNow(NOW + 100, WarState.NO_WAR)


def test_a_map_of_a_war_that_does_not_say_spectator_is_saved(desk):
    """That is the picture that is missing."""
    war = desk.list(header="battle_no_spectator")
    assert (war.phase, war.spectator, war.armed) == (ListPhase.BATTLE, None, False)
    assert desk.saved == ["war_part"]
    assert read_now(desk.directory).part is Part.UNKNOWN
