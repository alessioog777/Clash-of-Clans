"""The button "Fix it" of the window, and [F] in the terminal."""

import pytest
from test_app_state import made, order, shown

from cocbot.app_english import english
from cocbot.app_orders import carry_out
from cocbot.control_files import FIX_SCREEN, Phase
from cocbot.errors import (
    NoScreenModeError,
    ScreenBusyError,
    ScreenChangesError,
    ScreenFixError,
    ScreenNotRestoredError,
    WrongShapeError,
)
from cocbot.panel_run import OUTPUT_FILE, Mode, RunStatus

FARM = "--attack --upgrade --items --research"
WRONG = "WrongShapeError: wrong resolution: expected 1200x750, got 1147x645"


@pytest.fixture
def rig(tmp_path):
    return made(tmp_path)


def ends(rig, reason, **more):
    rig.world.state(Phase.STOPPED, **{"reason": reason, "args": FARM, "attack": True, **more})
    rig.world.child.code = 3
    rig.look()


def test_one_click_starts_the_same_run_which_may_change_the_screen(rig):
    ends(rig, WRONG)
    problem = shown(rig)["problem"]
    assert problem["fix"] == "Fix it"
    for word in (
        "16:10",
        "restarts",
        "flickers for about 20 seconds",
        "again when",
        "to the front",
    ):
        assert word in problem["text"]
    state = order(rig, do="fix_screen")
    assert rig.started == [["run", *FARM.split(), FIX_SCREEN]]
    assert state["problem"] is None and "flickers" in state["message"]
    carry_out(rig.panel, {"do": "fix_screen"})  # a second click
    assert len(rig.started) == 1


def test_what_needs_the_usual_shape_offers_it_on_a_16_9_screen(rig):
    error = "ShapeNotReadyError: ranked attacks: not ready on a 16:9 screen yet, nothing was done"
    ends(rig, error, args="--ranked")
    problem = shown(rig)["problem"]
    assert problem["fix"] == "Fix it" and "16:10 shape" in problem["text"]
    order(rig, do="fix_screen")
    # Only the game is started anew: the battles are begun by the user.
    assert rig.started == [["start", FIX_SCREEN]]


OLD = (
    "WrongShapeError: wrong resolution: expected 1200x750, got 1147x645 (game surface inside the "
    "window; the game was started on a 16:9 screen, the bot needs 16:10: cocbot start --fix-screen)"
)


def test_the_end_of_a_version_that_could_not_read_16_9_is_no_problem_any_more(rig):
    ends(rig, OLD)
    assert shown(rig)["problem"] is None
    order(rig, do="fix_screen")
    assert rig.started == []
    # Still one for a run that was asked for the 16:10 shape, and for any other shape.
    ends(rig, OLD, args=f"{FARM} {FIX_SCREEN}")
    assert shown(rig)["problem"]["fix"] == "Fix it"
    ends(rig, OLD.replace("16:9", "3:2"))
    assert shown(rig)["problem"]["fix"] == "Fix it"


def test_a_16_9_screen_without_a_16_10_size_is_not_called_useless(rig, tmp_path):
    error = "the screen (1366x768) has no 16:10 mode"
    ends(rig, f"NoScreenModeError: {error}")
    first, last = shown(rig), english(rig.panel.view.ended)
    order(rig, do="mode", mode="care")
    (tmp_path / OUTPUT_FILE).write_text(f"error: {error}\n", encoding="utf-8")
    rig.world.child.code = 3
    rig.look()
    for problem in (first["problem"], shown(rig)["problem"]):
        assert "another screen" not in problem["text"] and problem["fix"] == ""
        assert "normal attacks" in problem["text"] and "work" in problem["text"]
    assert "everything else works" in last
    for other in ("1920x1280", "1080x1920", "none", "1366x768, 1024x768"):
        ends(rig, f"NoScreenModeError: the screen ({other}) has no 16:10 mode")
        assert "cannot use this screen" in shown(rig)["problem"]["title"]


def test_it_is_not_asked_again_while_the_panel_is_open(rig):
    ends(rig, WRONG)
    order(rig, do="fix_screen")
    ends(rig, "control")
    order(rig, do="mode", mode="care")
    assert rig.started[1] == ["run", *Mode.CARE.flags(army=True), FIX_SCREEN]


def test_without_a_click_no_run_may_change_the_screen(rig):
    order(rig, do="fix_screen")
    assert rig.started == []
    order(rig, do="mode", mode="farm")
    assert FIX_SCREEN not in rig.started[0]


@pytest.mark.parametrize("args", ["--attack --once", "--night --once"])
def test_a_single_attack_is_never_made_twice(rig, args):
    ends(rig, WRONG, args=args, attack="--attack" in args, night="--night" in args)
    order(rig, do="fix_screen")
    assert rig.started == [["start", FIX_SCREEN]]


def test_a_trial_run_stays_one(rig):
    ends(rig, WRONG, dry_run=True)
    order(rig, do="fix_screen")
    assert rig.started == [["run", *FARM.split(), "--dry-run", FIX_SCREEN]]


def test_after_the_clan_war_only_the_game_is_started_anew(rig, tmp_path):
    order(rig, do="mode", mode="war")
    rig.job_runs()
    ends(rig, WRONG, war=True, attack=False, args=None)
    state = shown(rig)
    assert state["war"] is not None and state["problem"]["fix"]
    state = order(rig, do="fix_screen")
    assert rig.started[1:] == [["start", FIX_SCREEN]] and state["war"] is None
    assert rig.panel.view.status is RunStatus.STARTING
    rig.world.child.code = 0
    rig.look()
    assert shown(rig)["last"] == "The game is ready now." and shown(rig)["problem"] is None
    (tmp_path / OUTPUT_FILE).write_bytes(b"error: the screen (1920x1280) has no 16:10 mode\n")
    rig.world.child.code = 3
    rig.look()
    assert "cannot use this screen" in shown(rig)["problem"]["title"]


@pytest.mark.parametrize(
    ("error", "title"),
    [
        (NoScreenModeError("the screen (x) has no 16:10 mode"), "cannot use this screen"),
        (
            ScreenFixError("the game was not brought into the 16:10 shape: x"),
            "could not set the game to 16:10",
        ),
        (
            ScreenNotRestoredError("the screen could not be set back to x"),
            "not set your screen back",
        ),
        (ScreenChangesError("x and the game still needs new starts, so"), "too many restarts"),
        (
            ScreenBusyError("x, probably because of a full-screen program, so"),
            "not change your screen",
        ),
    ],
)
def test_what_did_not_work_is_said_without_a_button(rig, tmp_path, error, title):
    ends(rig, f"{type(error).__name__}: {error}")
    problem = shown(rig)["problem"]
    assert title in problem["title"] and problem["fix"] == ""
    assert english(rig.panel.view.ended)
    # The same from the error line of a command that did not get far.
    rig.world.now += 100
    rig.panel.press("1")
    (tmp_path / OUTPUT_FILE).write_text(f"error: {error}\n", encoding="utf-8")
    rig.world.child.code = 3
    rig.look()
    assert title in shown(rig)["problem"]["title"]


def test_the_key_of_the_terminal(rig):
    assert WrongShapeError("a", "b").exit_code == 3
    rig.panel.press("f")
    assert rig.started == []
    ends(rig, WRONG)
    assert "[F]" in rig.screen.text
    rig.key("f")
    assert rig.started == [["run", *FARM.split(), FIX_SCREEN]]
