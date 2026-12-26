"""Ranked battles in the panel: the question before them, what goes with them, how they went.
Nothing here starts a bot."""

import json
import time
from dataclasses import replace
from datetime import datetime

import pytest
from test_app_state import card, made, order, shown
from test_app_text import event, german
from test_panel import FOREIGN, NOW, STARTING, STOPPED, World, going, make_panel, text

from cocbot import cli, night_run
from cocbot.app_events import activity, news
from cocbot.app_orders import BadOrder, carry_out
from cocbot.control_files import RANKED_ENDS, ControlAction, Phase, new_id, read_request
from cocbot.panel import resume
from cocbot.panel_keys import CTRL_C, ESC, Ask, Do, press
from cocbot.panel_ranked import CLEAN, CRASHED, CUT_OFF, ENDED, OVER_S
from cocbot.panel_run import HARD_STOP_S, WRONG_SHAPE, Mode, RunStatus
from cocbot.panel_status import Status
from cocbot.panel_view import render
from cocbot.ranked_status import StatusFile
from cocbot.updates import RESUME_FILE, Updater, take_resume

ALL, ONE = "--ranked", "--ranked --once"
RANKED = (Mode.RANKED, Mode.RANKED_ONE)
OTHERS = [mode for mode in Mode if mode not in (*RANKED, Mode.WAR)]


def wrote(world, run_id, *stars, used=None, total=12, end="") -> None:
    """What the run ``run_id`` says about its battles; None: a battle without a result."""
    file = StatusFile(world.directory, run_id, lambda: world.now)
    for each in stars:
        file.began()
        file.now.attacks[-1].stars = each
    file.now.used, file.now.total, file.now.end = used, None if used is None else total, end
    file.save()


def ranked_run(world, *stars, phase=Phase.RUNNING, args=ALL, reason="", crashed=False, **more):
    state = world.state(phase, attack=False, args=args, reason=reason)
    wrote(world, state.run_id, *stars, **more)
    if crashed:
        world.locked = world.alive = False
    return state


@pytest.fixture
def rig(tmp_path):
    return made(tmp_path)


def test_a_stop_during_a_ranked_battle_waits_longer_for_the_alarm(rig):
    ranked_run(rig.world, 3, None)
    rig.look()
    order(rig, do="stop")
    for waited, overdue in ((HARD_STOP_S + 1, False), (OVER_S + 5, True)):
        rig.world.now = NOW + waited
        rig.look()
        assert rig.panel.view.overdue is overdue
    # The battle is over: the usual time.
    view = replace(rig.panel.view, waiting_s=HARD_STOP_S)
    assert not view.overdue
    view.ranked.attacks[-1].stars = 2
    assert view.overdue


@pytest.mark.parametrize("crashed", [True, False])
def test_no_farm_goes_on_after_an_update_over_a_battle_that_was_cut_off(tmp_path, crashed):
    world = World(tmp_path)
    end = {} if crashed else {"phase": Phase.STOPPED, "reason": "ranked:done", "end": "done"}
    ranked_run(world, 3, None if crashed else 2, crashed=crashed, **end)
    note = {"at": time.time(), "flags": ["--attack"], "dry_run": False}
    (tmp_path / RESUME_FILE).write_text(json.dumps(note), encoding="utf-8")
    resume(make_panel(world), world.runs, tmp_path)
    assert len(world.started) == (0 if crashed else 1)


# -- the keys --------------------------------------------------------------------------------


@pytest.mark.parametrize("view", [STOPPED, going(), going(RunStatus.PAUSED), going(mode=Mode.BOTH)])
def test_one_key_never_starts_ranked_battles(view):
    asked = press("8", Ask.NONE, view)
    assert (asked.do, asked.ask) == (Do.NOTHING, Ask.RANKED)
    do = Do.START if view is STOPPED else Do.SWITCH
    for key, mode in (("a", Mode.RANKED), ("E", Mode.RANKED_ONE)):
        answer = press(key, Ask.RANKED, view)
        assert (answer.do, answer.mode, answer.ask) == (do, mode, Ask.NONE)
    for key in ("n", ESC, CTRL_C):
        answer = press(key, Ask.RANKED, view)
        assert (answer.do, answer.ask) == (Do.NOTHING, Ask.NONE)
    for key in ("8", "j", "2", "\r"):
        answer = press(key, Ask.RANKED, view)
        assert (answer.do, answer.ask) == (Do.NOTHING, Ask.RANKED)


@pytest.mark.parametrize("view", [STARTING, FOREIGN, going(mode=Mode.WAR)])
def test_ranked_battles_are_refused_beside_something_else(view):
    for key, ask in (("8", Ask.NONE), ("a", Ask.RANKED), ("e", Ask.RANKED)):
        order = press(key, ask, view)
        assert (order.do, order.ask) == (Do.NOTHING, Ask.NONE) and order.message


@pytest.mark.parametrize("mode", RANKED)
def test_a_ranked_run_goes_on_as_it_is(mode):
    for key, ask in (("8", Ask.NONE), ("a", Ask.RANKED), ("e", Ask.RANKED)):
        order = press(key, ask, going(mode=mode))
        assert (order.do, order.ask) == (Do.NOTHING, Ask.NONE) and "läuft schon" in order.message
        assert press(key, ask, going(RunStatus.PAUSED, mode=mode)).do is Do.RESUME
    # Every other mode stops it first.
    for key in "124567":
        assert press(key, Ask.NONE, going(mode=mode)).do is Do.SWITCH


def test_the_flags_go_alone():
    for mode in RANKED:
        for army in (True, False):
            flags = mode.flags(army=army)
            args = cli.build_parser().parse_args(["run", *flags])
            night_run.check_play(args)
            assert args.ranked and args.once is (mode is Mode.RANKED_ONE) and args.army is army
            assert set(flags) <= {"--ranked", "--once", "--army"}
    assert not any("--ranked" in mode.flags(army=True) for mode in OTHERS)


# -- nothing by itself -----------------------------------------------------------------------


@pytest.mark.parametrize("args", [ALL, ONE])
def test_a_ranked_run_is_never_started_again(tmp_path, args):
    world = World(tmp_path)
    ranked_run(world, 3, args=args)
    assert world.runs.earlier() is None
    updater = Updater(world.runs, tmp_path, "1.0.0", clock=lambda: world.now)
    updater._found = "1.0.1"
    assert not updater.tick(world.runs.look(), busy=False)
    assert read_request(tmp_path) is None  # it plays on, the update waits


def test_a_note_of_an_update_cannot_start_ranked_battles(tmp_path):
    data = {"at": time.time(), "flags": ["--ranked"], "dry_run": False}
    (tmp_path / RESUME_FILE).write_text(json.dumps(data), encoding="utf-8")
    assert take_resume(tmp_path, time.time()) is None


@pytest.mark.parametrize(
    ("how", "starts"),
    [
        (dict(phase=Phase.STOPPED, reason="control"), True),
        (dict(phase=Phase.STOPPED, reason="once:done", args="--attack --once"), True),
        (dict(phase=Phase.STOPPED, reason="once:interrupted", args="--attack --once"), False),
        (dict(phase=Phase.STOPPED, reason="interrupt"), False),
        (dict(phase=Phase.STOPPED, reason="WatchdogGaveUp: x"), False),
        (dict(phase=Phase.RUNNING), False),
    ],
)
def test_ranked_follows_only_on_a_clean_stop(tmp_path, how, starts):
    world = World(tmp_path)
    state = world.state(args="--attack")
    panel = make_panel(world)
    panel.refresh()
    panel.press("8")
    panel.press("a")
    assert read_request(tmp_path).action is ControlAction.STOP and world.started == []
    world.state(**{"run_id": state.run_id, "args": "--attack"} | how)
    world.locked, world.alive = False, how["phase"] is Phase.STOPPED
    panel.refresh()
    panel.refresh()
    assert [argv[4:] for argv in world.started] == [["run", "--ranked", "--army"]] * starts
    assert ("nicht sauber gestoppt" in panel.message) is not starts and panel.next_mode is None


@pytest.mark.parametrize("reason", ["", "ranked:interrupted", "control"])
def test_nothing_follows_on_a_ranked_battle_that_was_cut_off(tmp_path, reason):
    world = World(tmp_path)
    state = ranked_run(world, 3, None)
    panel = make_panel(world)
    panel.refresh()
    panel.press("2")
    assert panel.next_mode is Mode.FARM
    phase = Phase.STOPPED if reason else Phase.RUNNING
    world.state(phase, run_id=state.run_id, args=ALL, attack=False, reason=reason)
    world.locked, world.alive = False, bool(reason)
    panel.refresh()
    assert panel.view.ended in CUT_OFF
    assert world.started == [] and panel.next_mode is None


def test_a_stopped_ranked_run_lets_the_farm_follow(tmp_path):
    world = World(tmp_path)
    state = ranked_run(world, 3)
    panel = make_panel(world)
    panel.refresh()
    panel.press("2")
    world.state(Phase.STOPPED, run_id=state.run_id, args=ALL, attack=False, reason="control")
    panel.refresh()
    assert [argv[5] for argv in world.started] == ["--attack"]


# -- how it ended ----------------------------------------------------------------------------


def test_every_end_has_its_words(tmp_path):
    assert set(ENDED) == set(RANKED_ENDS)
    for end in RANKED_ENDS:
        world = World(tmp_path)
        ranked_run(world, phase=Phase.STOPPED, reason=f"ranked:{end}", end=end)
        assert world.runs.look().ended == ENDED[end]
        # A stop that came in the same moment does not hide it.
        ranked_run(world, phase=Phase.STOPPED, reason="control", end=end)
        assert world.runs.look().ended == ENDED[end]
    ranked_run(world, phase=Phase.STOPPED, reason="ranked:new", end="")
    assert world.runs.look().ended == ENDED["unsure"] not in CLEAN


def test_an_error_or_a_crash_in_a_battle_says_to_look_at_the_game(tmp_path):
    world = World(tmp_path)
    ranked_run(world, 2, None, phase=Phase.STOPPED, reason="ScreenshotError: x")
    assert world.runs.look().ended == ENDED["interrupted"]
    ranked_run(world, 2, None, phase=Phase.STOPPED, reason="WrongShapeError: x")
    assert not world.runs.look().wrong_shape, "a restart of the game would lose the battle"
    ranked_run(world, 2, phase=Phase.STOPPED, reason="WrongShapeError: x")
    assert world.runs.look().ended == WRONG_SHAPE
    ranked_run(world, 2, None, crashed=True)
    assert world.runs.look().ended == CRASHED
    ranked_run(world, 2, crashed=True)
    assert world.runs.look().ended.startswith("unerwartet beendet: abgestürzt")
    # Without its file nobody knows whether a battle goes on.
    world.state(args=ALL, attack=False)
    world.locked = False
    assert world.runs.look().ended == CRASHED


def test_the_numbers_of_another_run_are_not_shown(tmp_path):
    world = World(tmp_path)
    wrote(world, new_id(), 3)
    world.state(args=ALL, attack=False)
    assert world.runs.look().ranked is None
    state = world.state(args="--attack")
    wrote(world, state.run_id, 3)
    assert world.runs.look().ranked is None


def test_the_terminal_asks_and_shows_the_result(tmp_path):
    world = World(tmp_path)
    ranked_run(world, 3, 2, phase=Phase.STOPPED, reason="ranked:done", used=12, end="done")
    now = datetime.fromtimestamp(NOW)
    screen = text(render(world.runs.look(), Status(), now))
    assert "2 Angriffe, 5 Sterne (im Turnier 12 von 12 gemacht)" in screen
    assert "[8] Gewertet" in screen and "später" not in screen
    question = text(render(STOPPED, Status(), now, ask=Ask.RANKED))
    assert "[A] alle" in question and "[E] nur einen" in question and "Liga" in question


# -- the window ------------------------------------------------------------------------------


def test_the_card_asks_and_the_answer_starts(tmp_path):
    for count, flags in (("all", ["--ranked"]), ("one", ["--ranked", "--once"])):
        rig = made(tmp_path / count)
        ranked = card(shown(rig), "ranked")
        assert (ranked["title"], ranked["key"], ranked["locked"]) == ("Ranked", "8", "")
        words = ranked["question"]["text"]
        assert "real attacks" in words and "counts for your league" in words
        assert "never signs up" in words and "finishes" not in words
        state = order(rig, do="mode", mode="ranked", count=count)
        assert rig.started == [["run", *flags, "--army"]] and rig.panel.ask is Ask.NONE
        ranked = card(state, "ranked")
        assert ranked["active"] and ranked["question"] is None
        assert [each["mode"] for each in state["cards"] if each["question"]] == []
        order(rig, do="mode", mode="ranked", count=count)  # a second click
        assert len(rig.started) == 1


@pytest.mark.parametrize("count", [None, "", "All", 1, True, ["all"]])
def test_an_order_without_the_answer_starts_nothing(rig, count):
    with pytest.raises(BadOrder):
        carry_out(rig.panel, {"do": "mode", "mode": "ranked", "count": count})
    assert rig.started == [] and rig.panel.ask is Ask.NONE


def test_the_question_says_what_is_dropped(rig):
    rig.bot()
    words = card(shown(rig), "ranked")["question"]["text"]
    assert "finishes what it is doing first. Home Farm does not start again" in words
    order(rig, do="mode", mode="care")
    words = card(shown(rig), "ranked")["question"]["text"]
    assert "Village Care does not start then." in words
    state = order(rig, do="mode", mode="ranked", count="one")
    assert card(state, "ranked")["next"] and "switches to Ranked (one attack)" in state["pending"]
    assert "does not start then" not in card(state, "ranked")["question"]["text"]
    assert state["drops"] == "Ranked (one attack) does not start then."
    rig.bot_ends()
    assert rig.started == [["run", "--ranked", "--once", "--army"]]


def test_a_single_attack_that_has_not_begun_is_named(rig):
    rig.bot(args="--attack --once")
    words = card(shown(rig), "ranked")["question"]["text"]
    assert "If the Single Attack has not started yet" in words and "start again" not in words


def test_leaving_a_ranked_run_says_what_is_not_made(rig):
    ranked_run(rig.world, 3)
    rig.look()
    state = shown(rig)
    assert state["mode"] == "ranked" and state["drops"].startswith("Ranked attacks that have not")
    assert card(state, "farm")["ask"] and card(state, "war")["ask"]
    assert not card(state, "ranked")["ask"] and card(state, "ranked")["active"]


def test_ranked_and_clan_war_never_go_together(rig):
    order(rig, do="mode", mode="war")
    order(rig, do="mode", mode="ranked", count="all")  # the page of the war is open
    assert rig.started == [["war", "--list"]]
    rig.job_runs()
    order(rig, do="war_back")
    rig.look()
    assert rig.panel.next_mode is None
    state = order(rig, do="mode", mode="ranked", count="all")
    assert rig.started == [["war", "--list"]] and card(state, "ranked")["next"]


@pytest.mark.parametrize(
    ("stars", "more", "title", "sub"),
    [
        ((3, 3, 2), dict(end="done", used=12), "3 ranked attacks, 8 stars", "12 of 12 attacks"),
        ((1,), dict(end="done", used=4), "1 ranked attack, 1 star", "4 of 12 attacks"),
        ((), dict(end="none_left", used=12), "No ranked attack was made", "12 of 12 attacks"),
        ((3,), dict(end="", used=3), "1 ranked attack, 3 stars", "Pick a card"),
    ],
)
def test_the_window_says_how_it_went(rig, stars, more, title, sub):
    reason = f"ranked:{more['end']}" if more["end"] else "control"
    ranked_run(rig.world, *stars, phase=Phase.STOPPED, reason=reason, **more)
    rig.look()
    state = shown(rig)
    assert state["title"] == title and state["sub"].startswith(sub)
    assert state["problem"] is None and state["last"]


@pytest.mark.parametrize("end", [end for end in RANKED_ENDS if end not in ("done", "none_left")])
def test_a_bad_end_has_a_banner_beside_the_result(rig, end):
    ranked_run(rig.world, 2, None, phase=Phase.STOPPED, reason=f"ranked:{end}", used=3, end=end)
    rig.look()
    state = shown(rig)
    assert state["title"] == "2 ranked attacks, 2 stars"
    assert "stars of 1 ranked attack were not read" in state["sub"]
    assert state["problem"]["level"] == ("error" if end in ("interrupted", "unsure") else "warn")
    assert state["problem"]["title"] and state["last"] == "" and not german(json.dumps(state))
    # The count of the card is older than the last attack after a cut.
    assert ("3 of 12" in state["sub"]) is (end in ("army_not_full", "not_ranked"))


def test_a_crash_in_a_battle_says_to_look_first(rig):
    ranked_run(rig.world, None, crashed=True)
    rig.look()
    problem = shown(rig)["problem"]
    assert "interrupted" in problem["title"] and "Just start it again" not in problem["text"]


def test_a_dry_run_is_no_problem(rig):
    state = rig.world.state(
        Phase.STOPPED, args=ALL, attack=False, dry_run=True, reason="ranked:no_battle"
    )
    wrote(rig.world, state.run_id, end="no_battle")
    rig.look()
    assert shown(rig)["problem"] is None and "trial run" in shown(rig)["last"]


def test_the_progress_while_it_plays(rig):
    at = datetime.fromtimestamp(NOW + 2).strftime("%Y-%m-%d %H:%M:%S,000")
    line = f"{at} INFO cocbot.x: event=attack_commit\n"
    (rig.directory / "cocbot.log").write_text(line, encoding="utf-8")
    ranked_run(rig.world, 3, 2, None, used=2)
    rig.world.now += 10
    rig.look()
    state = shown(rig)
    assert state["title"] == "Attacking"
    assert state["sub"].endswith("Ranked attack no. 3 of this run, 5 stars so far.")
    ranked_run(rig.world, 3, phase=Phase.PAUSED, used=2)
    rig.look()
    assert shown(rig)["sub"].endswith("carry on. 1 ranked attack made, 3 stars.")


def test_the_events_of_a_ranked_run():
    assert activity(event("ranked_start")) == "Getting a ranked attack ready"
    note = news(event("ranked_end end=done attacks=2 stars=5 used=12 total=12"))
    assert (note.text, note.kind) == ("Ranked is over: 2 attacks made, 5 stars", "attack")
    assert news(event("ranked_end end=none_left attacks=0")).text.endswith("0 attacks made")
    assert news(event("ranked_try_failed tries=1")).group == "problem"
