"""The enemy page of the panel when somebody else has the game, and leaving the terminal."""

import pytest
from test_panel_clan import Rig
from test_panel_input import reader, wheel

from cocbot.control_files import ControlAction, Phase, new_id, read_request
from cocbot.panel import run_panel
from cocbot.panel_clan import START_WAIT_S, Stage
from cocbot.panel_input import MouseRecord
from cocbot.panel_keys import ESC, Ask, Do, press
from cocbot.panel_run import FOREIGN_AFTER_S, Mode, RunStatus, RunView
from cocbot.panel_view import farewell
from cocbot.war_files import (
    ListPhase,
    TargetCode,
    WarBase,
    WarList,
    read_list,
    read_pick,
    take_pick,
    write_list,
)

GOING_HOME = RunView(RunStatus.RUNNING, Mode.WAR, pid=77, waiting=ControlAction.STOP)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def begin(rig, stage: Stage) -> None:
    """A bot was stopped for the page, and the job of ``stage`` was started."""
    rig.bot()
    rig.key("3")
    rig.bot_ends()
    if stage is Stage.TARGET:
        rig.listed()
        rig.key("4", "\r", "j")
    assert rig.desk.stage is stage


def other_bot(rig) -> None:
    """It got the input lock first, so our job ends with an error."""
    rig.world.child.code = 2
    rig.other = rig.world.state(attack=True)


# -- somebody else has the game --------------------------------------------------------------


@pytest.mark.parametrize("stage", [Stage.LIST, Stage.TARGET])
@pytest.mark.parametrize("controllable", [True, False])
def test_a_job_that_did_not_get_the_game_is_not_waited_for(rig, stage, controllable):
    begin(rig, stage)
    other_bot(rig)
    if not controllable:
        rig.world.state(Phase.STOPPED, reason="control")
        rig.world.locked = True
        rig.look()
        rig.world.now += FOREIGN_AFTER_S
    assert "Another copy of the bot is using the game." in rig.look()
    assert rig.desk.stage is Stage.READY
    # The bot of before cannot be started beside it.
    started = len(rig.started)
    assert "The game is busy" in rig.key("w") and len(rig.started) == started
    before = read_request(rig.directory)
    assert "hört auf" not in rig.key(ESC)
    rig.desk.close()
    assert read_request(rig.directory) == before


@pytest.mark.parametrize("left", [True, False])
def test_the_bot_of_somebody_else_is_never_stopped(rig, left):
    """The panel ends before it has looked again."""
    begin(rig, Stage.LIST)
    if left:
        assert "hört auf" in rig.key(ESC)
    before = read_request(rig.directory)
    other_bot(rig)
    rig.desk.close()
    assert read_request(rig.directory) == before and rig.slept == 0


def test_a_list_that_was_read_is_shown_although_another_bot_runs_already(rig):
    rig.key("3")
    rig.job_runs()
    bases = (WarBase(1, 2, "Gegner1"),)
    write_list(rig.directory, WarList(
        new_id(), "0" * 64, rig.world.now, ListPhase.UNKNOWN, None, False, True, bases,
    ))  # fmt: skip
    other_bot(rig)
    assert "Gegner1" in rig.look() and "anderer Bot" not in rig.screen.text


# -- leaving while a job goes on ---------------------------------------------------------------


@pytest.mark.parametrize("stage", [Stage.LIST, Stage.TARGET])
def test_a_job_that_is_still_starting_is_stopped_as_well(rig, stage):
    begin(rig, stage)
    pick = read_pick(rig.directory)

    def soon():
        if rig.slept >= 2:
            rig.job_runs()

    rig.while_asleep = soon
    rig.desk.close()
    request = read_request(rig.directory)
    assert (request.run_id, request.action) == (rig.job.run_id, ControlAction.STOP)
    assert rig.slept == 2
    if stage is Stage.TARGET:
        # Even a job that comes too late to be asked does nothing.
        assert pick is not None
        code = take_pick(rig.directory, pick.id, read_list(rig.directory), rig.world.now)
        assert code is TargetCode.NO_PICK


def test_the_panel_does_not_wait_for_ever_nor_against_ctrl_c(rig):
    begin(rig, Stage.LIST)
    rig.desk.close()
    assert rig.slept == START_WAIT_S

    def impatient():
        raise KeyboardInterrupt

    rig.while_asleep = impatient
    rig.desk.close()
    assert rig.slept < START_WAIT_S + 1


def test_leaving_during_a_war_job_does_not_promise_a_bot(rig):
    begin(rig, Stage.LIST)
    rig.job_runs()
    rig.key(ESC)
    stop = read_request(rig.directory)
    text = rig.key("q")
    assert rig.panel.ask is Ask.LEAVE_WAR
    assert "danach steht der Bot still" in " ".join(text.split()) and "weiterlaufen?" not in text
    assert "Terminal verlassen?" not in rig.key("n") and not rig.panel.done
    rig.key("q", "x")
    assert rig.panel.ask is Ask.LEAVE_WAR
    rig.key("j")
    assert rig.panel.done and read_request(rig.directory) == stop
    assert "Der Bot steht danach still." in farewell(rig.panel.view, stopped=True)


def test_a_war_job_is_never_told_to_go_on():
    for ask in (Ask.LEAVE, Ask.LEAVE_WAR):
        assert press("j", ask, GOING_HOME).do is Do.LEAVE


def test_the_last_line_says_what_goes_on():
    stopped = RunView(RunStatus.STOPPED)
    assert "steht still" in farewell(stopped, stopped=True)
    assert farewell(stopped, stopped=False) == "Terminal verlassen."
    assert "steht" not in farewell(GOING_HOME, stopped=False)
    assert "läuft weiter" in farewell(RunView(RunStatus.RUNNING, Mode.FARM, pid=7), stopped=False)


# -- a click that was made before the rows moved -------------------------------------------------


def test_a_click_read_together_with_the_wheel_does_not_hit_another_base(tmp_path):
    rig = Rig(tmp_path, size=(80, 17))
    rig.key("3")
    rig.listed()
    y = rig.screen.row("Gegner3")
    # One read of the console brings both: the click was aimed at the rows before the turn.
    source, console, _ = reader([wheel(-120), MouseRecord(9, y, 1, 0)])
    asked = []

    def wait(seconds):
        event = source.wait(seconds)
        asked.append(rig.desk.page.asking)
        if event is None:
            rig.panel.done = True
        return event

    run_panel(rig.panel, rig.screen, wait)
    assert not console.batches and set(asked) == {None}
