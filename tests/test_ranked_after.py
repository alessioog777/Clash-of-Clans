"""What the window does about ranked battles that were cut off, are long over or were not read,
and what may follow on them. Nothing here starts a bot."""

import json
from dataclasses import replace
from datetime import datetime

import pytest
from frames import REPO_ROOT
from test_app_state import card, made, order, shown
from test_app_text import german
from test_panel import FOREIGN, NOW, STOPPED, World, make_panel, text
from test_ranked_panel import ALL, ranked_run

from cocbot import cli, run_cli
from cocbot.config import load_config
from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.errors import VisionError
from cocbot.panel_clan import Stage
from cocbot.panel_keys import Ask
from cocbot.panel_ranked import CLEAN, CRASHED, CUT_OFF, ENDED, OLD_S, OVER_S
from cocbot.panel_run import Mode, RunStatus
from cocbot.panel_status import Status
from cocbot.panel_view import render
from cocbot.ranked_status import FILE, StatusFile, read_status
from cocbot.updates import Updater


@pytest.fixture
def rig(tmp_path):
    return made(tmp_path)


def cut_off(rig, state, how: str) -> None:
    if how == "crash":
        rig.world.locked = rig.world.alive = False
    else:
        rig.world.state(Phase.STOPPED, run_id=state.run_id, args=ALL, attack=False, reason=how)
    rig.look()


# -- the clan war ----------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["crash", "ranked:interrupted", "control", "WatchdogGaveUp: x"])
def test_the_war_page_starts_no_job_over_a_battle_that_was_cut_off(rig, how):
    state = ranked_run(rig.world, 3, None)
    rig.look()
    order(rig, do="mode", mode="war")
    assert rig.desk.stage is Stage.STOPPING
    cut_off(rig, state, how)
    for _ in range(3):
        rig.look()
    page = shown(rig)
    assert rig.started == [] and rig.desk.stage is Stage.READY and not page["war"]["busy"]
    assert page["problem"]["title"] == "A ranked battle was interrupted"
    # Back home it is still there.
    page = order(rig, do="war_back")
    assert page["war"] is None and page["title"] == "2 ranked attacks, 3 stars"
    assert page["problem"]["title"] == "A ranked battle was interrupted" and rig.started == []


def test_the_terminal_says_so_on_the_war_page_and_reads_when_told(rig):
    state = ranked_run(rig.world, None)
    rig.look()
    rig.key("3")
    cut_off(rig, state, "crash")
    screen = " ".join(rig.screen.text.split())
    assert "may still be going on. Look at the game now." in screen and rig.started == []
    rig.world.alive = True
    rig.key("r")
    assert rig.started == [["war", "--list"]]


def test_the_war_page_goes_on_after_a_ranked_run_that_stopped_between_two_battles(rig):
    state = ranked_run(rig.world, 3)
    rig.look()
    order(rig, do="mode", mode="war")
    cut_off(rig, state, "control")
    assert rig.started == [["war", "--list"]]


# -- an update -------------------------------------------------------------------------------


def with_update(world):
    panel = make_panel(world)
    updater = Updater(world.runs, world.directory, "1.0.0", clock=lambda: world.now)
    panel._updater = updater
    panel.refresh()
    updater._found = "1.0.1"
    return panel


@pytest.mark.parametrize("keys", ["8a", "8e", "1"])
def test_an_update_never_goes_with_the_start_of_a_run(tmp_path, keys):
    world = World(tmp_path)
    state = world.state(args="--attack")
    panel = with_update(world)
    for key in keys:
        panel.press(key)
    assert panel.next_mode is not None
    world.now += 5
    world.state(Phase.STOPPED, run_id=state.run_id, since=NOW, args="--attack", reason="control")
    for _ in range(3):
        panel.refresh()
        world.now += 1
        assert len(world.started) == 1 and not panel.updating and not panel.done
        assert panel.view.status is RunStatus.STARTING


def test_an_update_goes_on_when_nothing_was_ordered(tmp_path):
    world = World(tmp_path)
    world.state(Phase.STOPPED, reason="control")
    panel = with_update(world)
    panel.refresh()
    assert panel.updating and panel.done


# -- a mode that did not start ---------------------------------------------------------------


def test_that_a_mode_did_not_start_stays_until_the_next_order(tmp_path):
    world = World(tmp_path)
    state = ranked_run(world, 3, None)
    panel = with_update(world)
    panel.press("2")
    world.state(Phase.STOPPED, run_id=state.run_id, args=ALL, reason="ranked:interrupted")
    for _ in range(3):
        panel.refresh()
        world.now += 100_000
        assert "Farmen startet nicht" in panel.message
        assert not panel.updating, "the update would take the message away"
    panel.press("x")
    assert "startet nicht" in panel.message
    panel.press("2")
    assert len(world.started) == 1 and "startet nicht" not in panel.message


def test_the_message_goes_when_somebody_else_starts_a_bot(tmp_path):
    world = World(tmp_path)
    state = ranked_run(world, None)
    panel = make_panel(world)
    panel.refresh()
    panel.press("2")
    world.state(Phase.STOPPED, run_id=state.run_id, args=ALL, reason="ranked:interrupted")
    panel.refresh()
    assert panel.message
    world.state(args="--attack")
    panel.refresh()
    assert panel.message == ""


# -- what is long over -----------------------------------------------------------------------


@pytest.mark.parametrize("how", ["crash", "ranked:interrupted"])
def test_the_alarm_ends_when_the_battle_must_be_over(rig, how):
    state = ranked_run(rig.world, 3, None)
    cut_off(rig, state, how)
    rig.world.now = NOW + OVER_S - 1
    problem = shown(rig)["problem"]
    assert problem["level"] == "error" and "may still be going on" in problem["text"]
    title = problem["title"]
    rig.world.now = NOW + 7 * 86400
    rig.look()
    state = shown(rig)
    problem = state["problem"]
    assert (problem["level"], problem["title"]) == ("warn", title)
    assert "may still" not in problem["text"] and "over by now" in problem["text"]
    at = datetime.fromtimestamp(NOW)
    assert f"{at:%b} {at.day}, {at:%H:%M}" in problem["text"] and f"{at:%H:%M}" in state["sub"]
    assert not german(json.dumps(state))
    screen = " ".join(rig.screen.text.split())
    assert "wie er ausging" in screen and "läuft vielleicht noch" not in screen
    assert f"zuletzt {at:%d.%m. %H:%M}" in screen
    # Also then nothing follows by itself.
    assert rig.panel.view.cut_off and not rig.panel.view.lets_start(Mode.FARM)


def test_an_old_result_has_its_time(rig):
    ranked_run(rig.world, 3, phase=Phase.STOPPED, reason="ranked:done", used=4, end="done")
    rig.look()
    assert "Last attack" not in shown(rig)["sub"]
    rig.world.now = NOW + OLD_S
    assert shown(rig)["sub"].endswith(f"Last attack: {datetime.fromtimestamp(NOW):%H:%M}.")


# -- no false alarm --------------------------------------------------------------------------


def test_a_run_cut_off_before_its_first_battle_is_no_battle_cut_off(rig):
    ranked_run(rig.world, crashed=True)
    rig.look()
    assert not rig.panel.view.cut_off and "ranked" not in shown(rig)["problem"]["title"].lower()


@pytest.mark.parametrize("how", ["control", "crash"])
def test_a_battle_that_is_over_but_was_not_read_is_not_cut_off(rig, how):
    state = ranked_run(rig.world, 3, None)
    file = StatusFile(rig.directory, state.run_id, lambda: rig.world.now)
    file.now = read_status(rig.directory)
    file.now.attacks[-1].finished = True
    file.save()
    rig.look()
    assert "2 ranked attacks made, 3 stars." in shown(rig)["sub"]
    cut_off(rig, state, how)
    assert not rig.panel.view.cut_off
    page = shown(rig)
    assert "stars of 1 ranked attack were not read" in page["sub"]
    assert (page["problem"] is None) is (how == "control")


def test_a_battle_whose_end_nobody_saw_is_cut_off_also_when_the_run_was_unsure(rig):
    ranked_run(rig.world, None, phase=Phase.STOPPED, reason="control", end="unsure")
    rig.look()
    assert rig.panel.view.ended == ENDED["interrupted"]


def test_a_status_that_cannot_be_written_is_not_left_behind(tmp_path, monkeypatch):
    world = World(tmp_path)
    state = ranked_run(world)
    file = StatusFile(tmp_path, state.run_id, lambda: NOW)

    def refuse(*_args):
        raise OSError("full")

    monkeypatch.setattr("cocbot.ranked_status.write_json", refuse)
    file.began()
    assert not (tmp_path / FILE).exists()
    world.locked = world.alive = False
    assert world.runs.look().ended == CRASHED


def test_a_count_that_was_not_read_does_not_blame_the_battles(rig):
    ranked_run(rig.world, 3, 3, phase=Phase.STOPPED, reason="ranked:count_unread", used=11,
               end="count_unread")  # fmt: skip
    rig.look()
    state = shown(rig)
    assert state["title"] == "2 ranked attacks, 6 stars" and "11 of 12" not in state["sub"]
    assert state["problem"]["level"] == "warn"
    assert "battles are over" in state["problem"]["text"]
    assert ENDED["count_unread"] not in (*CLEAN, *CUT_OFF)


def test_a_run_says_before_anything_else_that_no_battle_was_begun(tmp_path, monkeypatch):
    config = load_config(REPO_ROOT / "config" / "default.toml")
    config = replace(config, logging=replace(config.logging, dir=tmp_path))
    before = []

    def registry(_args, _config, _classifier, control, *_more):
        before.append((control.state.run_id, read_status(tmp_path)))
        raise VisionError("cut off here")

    monkeypatch.setattr(run_cli, "go_first", lambda: None)
    monkeypatch.setattr(run_cli, "build_classifier", lambda _config: None)
    monkeypatch.setattr(run_cli, "_run_registry", registry)
    args = cli.build_parser().parse_args(["run", "--ranked", "--dry-run"])
    with pytest.raises(VisionError):
        run_cli.cmd_run(args, config, None, None, None)
    [(run_id, status)] = before
    assert status.run_id == run_id and status.attacks == [] and status.end == ""


# -- a trial run -----------------------------------------------------------------------------


def test_a_trial_run_does_not_speak_of_real_attacks(rig):
    rig.world.runs.dry_run = True
    ranked = card(shown(rig), "ranked")
    words = " ".join((ranked["text"], ranked["question"]["title"], ranked["question"]["text"]))
    assert "trial run" in words and "No attack is started" in words
    assert "real" not in words.lower() and "taken back" not in words
    rig.bot()
    words = card(shown(rig), "ranked")["question"]["text"]
    assert "trial run" in words and "Home Farm does not start again" in words
    rig.key("8")
    screen = " ".join(rig.screen.text.split())
    assert rig.panel.ask is Ask.RANKED and "Probelauf" in screen and "Echte" not in screen
    assert read_request(rig.directory) is None
    order(rig, do="mode", mode="ranked", count="one")
    assert read_request(rig.directory).action is ControlAction.STOP


def test_the_question_in_the_terminal_stays_as_it_was():
    now = datetime.fromtimestamp(NOW)
    assert "Echte" in text(render(STOPPED, Status(), now, ask=Ask.RANKED))
    assert "Echte" not in text(render(FOREIGN, Status(), now))
