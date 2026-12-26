"""Clan War beside a bot that goes on: opening the page changes nothing about the run, and the
kinds of runs that a stop, an update or a new version must not lose."""

import pytest
from test_app_state import card, made, order, shown
from test_panel_war_part import WATCHING

from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.panel_keys import ESC
from cocbot.panel_run import Mode
from cocbot.panel_war import MIN_WIDTH
from cocbot.updates import RESUME_FILE, Updater, take_resume
from cocbot.war_status import save_now


@pytest.fixture
def rig(tmp_path):
    rig = made(tmp_path)
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    return rig


def with_update(rig):
    updater = Updater(rig.world.runs, rig.directory, "1.0.0", clock=lambda: rig.world.now)
    rig.panel._updater = updater
    updater._found = "1.0.1"
    rig.look()
    assert read_request(rig.directory).action is ControlAction.STOP
    return rig.directory / RESUME_FILE


@pytest.mark.parametrize("back", [True, False])
def test_a_switch_that_was_chosen_still_happens(rig, back):
    rig.key("1")
    first = read_request(rig.directory)
    rig.key("3", *([ESC] if back else []))
    assert rig.panel.next_mode is Mode.CARE and read_request(rig.directory) == first
    rig.bot_ends()
    assert rig.started == [["run", *Mode.CARE.flags(army=True)]]
    assert (rig.desk.page is None) is back


def test_reading_again_takes_the_place_of_the_switch(rig):
    rig.key("1", "3")
    assert "Village Care does not start then." in shown(rig)["drops"]
    rig.key("r", "y")
    assert rig.panel.next_mode is None
    rig.bot_ends()
    assert rig.started == [["war", "--list"]]


def test_an_update_goes_on_after_the_page_was_open(rig):
    note = with_update(rig)
    rig.key("3")
    assert rig.desk.page is not None and note.exists()
    assert "New version: the bot finishes up" in rig.screen.text
    state = shown(rig)
    assert "A new version is here" in state["war"]["message"]
    assert "the new version waits" in state["footer"]
    rig.bot_ends()
    assert rig.panel.updating and note.exists() and rig.started == []


def test_an_update_found_while_the_page_is_open_stops_the_bot(rig):
    rig.key("3")
    assert with_update(rig).exists() and rig.desk.page is not None


def test_a_question_on_the_page_holds_the_update_back_and_the_note_survives(rig):
    note = with_update(rig)
    rig.key("3", "r")
    rig.bot_ends()
    assert not rig.panel.updating
    assert "when you open Cocbot again" in shown(rig)["footer"]
    rig.panel.leave()  # the window is closed before the update is installed
    assert take_resume(rig.directory, rig.world.now).flags == Mode.FARM.flags(army=False)
    assert not note.exists()


def test_closing_the_window_beside_a_bot_that_still_finishes_lets_it_go_on(rig):
    note = with_update(rig)
    rig.key("3")
    rig.panel.leave()
    assert read_request(rig.directory).action is ControlAction.RESUME and not note.exists()


@pytest.mark.parametrize("plan", [False, True])
def test_a_job_after_the_stop_for_an_update_offers_the_run_of_before(rig, plan):
    note = with_update(rig)
    rig.key("3", "r")
    rig.bot_ends()  # stopped, and the question is still open
    if plan:
        order(rig, do="war_friend", number=3, enemy=9)
    else:
        rig.key("y")
    assert rig.started[-1][0] == "war" and not note.exists()
    rig.job_runs()
    rig.job_ends()
    assert not rig.panel.updating and shown(rig)["war"]["go_on"] == "Home Farm"
    rig.key("w")
    assert rig.started[-1] == ["run", *Mode.FARM.flags(army=False)]


def test_a_job_that_cannot_start_still_offers_the_run_of_before(rig, monkeypatch):
    with_update(rig)
    rig.key("3", "r")
    rig.bot_ends()

    def broken(*_job):
        raise OSError("no")

    monkeypatch.setattr(rig.world.runs, "start_war", broken)
    rig.key("y")
    assert shown(rig)["war"]["go_on"] == "Home Farm"


@pytest.mark.parametrize("wide", [80, MIN_WIDTH + 1])
def test_the_terminal_says_what_a_stop_takes_away(tmp_path, wide):
    rig = made(tmp_path, size=(wide, 40))
    rig.bot(args="--attack --once")
    assert "Dropped if not begun: Single Attack." in rig.key("3")
    rig.key(ESC)
    save_now(rig.directory, WATCHING, None, rig.world.now)
    assert "Dropped" not in rig.key("3")  # beside it nothing is lost yet
    assert "Dropped if not begun: Single Attack." in rig.key("f", "3", "\r")
    assert "against ENEMY number + Enter: 9_" in rig.key("9")
    rig.key(ESC, ESC, ESC, ESC, "1", "3")
    assert "Dropped: Village Care." in rig.key("r")
    assert "Dropped: Village Care." in rig.key("y")
    rig.bot_ends()
    assert "Dropped" not in rig.screen.text


def test_reading_again_during_an_update_keeps_the_bot_off(rig):
    note = with_update(rig)
    rig.key("3", "r", "y")
    assert not note.exists()
    rig.bot_ends()
    assert rig.started == [["war", "--list"]] and not rig.panel.updating


def test_a_page_that_stops_the_bot_still_drops_what_was_to_follow(tmp_path):
    rig = made(tmp_path)
    rig.bot()
    note = with_update(rig)
    rig.key("1", "3")
    assert rig.panel.next_mode is None and not note.exists()


# -- what the window says --------------------------------------------------------------------


def test_the_card_of_a_war_we_only_watch_promises_no_target(rig):
    text = card(shown(rig), "war")["text"]
    assert "not in this war" in text and "pick" not in text
    rig.world.now += 200_000  # that war is over
    assert "you pick the target" in card(shown(rig), "war")["text"]


@pytest.mark.parametrize(
    ("args", "name"), [("--attack --once", "Single Attack"), ("--night --once", "Night Attack")]
)
def test_a_single_attack_that_would_be_lost_is_said(rig, args, name):
    assert shown(rig)["drops"] == ""
    rig.bot(args=args, attack="--attack" in args, night="--night" in args)
    assert name in shown(rig)["drops"] and "does not happen" in shown(rig)["drops"]
    rig.world.state(Phase.STOPPED, args=args, reason="once:done")
    rig.look()
    assert shown(rig)["drops"] == ""


# -- the night village of before -------------------------------------------------------------


@pytest.mark.parametrize("phase", [Phase.RUNNING, Phase.PAUSED])
def test_an_old_night_run_can_be_switched_to_the_real_night_farm(rig, phase):
    rig.bot(phase, args="--upgrade --night", attack=False, night=True)
    night = card(shown(rig), "night")
    assert night["active"] and night["ask"]
    order(rig, do="mode", mode="night")
    assert rig.panel.next_mode is Mode.NIGHT
    rig.bot_ends()
    assert rig.started == [["run", *Mode.NIGHT.flags(army=True)]]


def test_todays_night_farm_is_already_running(rig):
    flags = " ".join(Mode.NIGHT.flags(army=True))
    rig.bot(args=flags, attack=False, night=True)
    assert not card(shown(rig), "night")["ask"]
    assert "already running" in order(rig, do="mode", mode="night")["message"]
    assert read_request(rig.directory) is None
