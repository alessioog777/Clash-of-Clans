"""``cocbot ranked`` and the switch ``cocbot run --ranked``."""

from contextlib import nullcontext

import cv2
import pytest
from attack_rig import quick_classifier
from fakes import FakeClock
from frames import REPO_ROOT, SIZE, shipped_classifier, shipped_scout_layout
from ranked_rig import RankedSim, wire
from test_panel import World
from test_ranked_look import menu, window

from cocbot import cli, night_run, ranked_cli, run_cli
from cocbot.config import load_config
from cocbot.control import RunControl
from cocbot.control_files import RANKED_ENDS, RUN_SWITCHES, Phase, read_state
from cocbot.errors import InputError
from cocbot.ranked_run import RankedRoutine
from cocbot.ranked_tap import START, RankedTapper, ranked_buttons
from cocbot.state import Screen


def arguments(*argv):
    return cli.build_parser().parse_args(list(argv))


@pytest.mark.parametrize(
    "other", ["--attack", "--upgrade", "--items", "--research", "--night", "--night-farm"]
)
def test_ranked_goes_with_no_farm_and_no_other_routine(other):
    argv = ["run", "--ranked", other, *(["--night"] if other == "--night-farm" else [])]
    with pytest.raises(InputError, match="goes alone"):
        night_run.check_play(arguments(*argv))


@pytest.mark.parametrize("more", [[], ["--once"], ["--army"], ["--once", "--army", "--dry-run"]])
def test_what_a_ranked_run_may_have(more):
    args = arguments("run", "--ranked", *more)
    night_run.check_play(args)
    assert args.ranked and not args.attack


def test_no_other_run_is_a_ranked_one():
    assert not arguments("run", "--attack", "--once").ranked
    assert "--ranked" in RUN_SWITCHES


def test_the_registry_holds_the_ranked_battles_alone(tmp_path, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a routine of another run was built")

    others = (
        "make_farm", "items_for_run", "make_upgrader", "research_village_wrap",
        "make_apprentice_routine", "add_to_run", "obstacles_village_wrap",
        "rewards_village_wrap", "night_for_run",
    )  # fmt: skip
    for name in others:
        monkeypatch.setattr(run_cli, name, refuse)
    config = load_config(REPO_ROOT / "config" / "default.toml")
    control = RunControl(tmp_path)
    registry = run_cli._run_registry(
        arguments("run", "--ranked", "--once"), config, shipped_classifier(), control,
        lambda s: None, lambda: 0.0,
    )  # fmt: skip
    routine = registry.get(Screen.VILLAGE).__self__
    assert isinstance(routine, RankedRoutine) and control.ended() == ""
    routine.ended = "not_signed_up"
    with control:
        control.step(0.0)
        assert not control.holds(Screen.BATTLE_ACTIVE), "a battle goes on to its end"
        assert control.holds(Screen.VILLAGE)
    state = read_state(tmp_path)
    assert (state.phase, state.reason) == (Phase.STOPPED, "ranked:not_signed_up")


def test_a_failed_army_selection_reaches_the_ranked_routine(tmp_path, monkeypatch):
    class Army:
        failed = ""

        def wrap(self, village):
            return village

    army = Army()
    monkeypatch.setattr(run_cli, "make_army_routine", lambda *_args, **_kwargs: army)
    config = load_config(REPO_ROOT / "config" / "default.toml")
    registry = run_cli._run_registry(
        arguments("run", "--ranked", "--army"), config, shipped_classifier(), RunControl(tmp_path),
        lambda s: None, lambda: 0.0,
    )  # fmt: skip
    routine = registry.get(Screen.VILLAGE).__self__
    assert routine._not_ready() == ""
    army.failed = "no Use button"
    assert routine._not_ready() == "no Use button"


def test_the_panel_never_starts_a_ranked_run_again_by_itself(tmp_path, monkeypatch):
    world = World(tmp_path)
    world.state(args="--ranked --army")
    assert world.runs.earlier() is None
    started = []
    monkeypatch.setattr(world.runs, "_launch", lambda mode, command: started.append(command))
    world.runs.fix_screen()
    assert started == [("start", "--fix-screen")], "only the game"


def test_the_ends_are_words():
    assert len(set(RANKED_ENDS)) == len(RANKED_ENDS) and "" not in RANKED_ENDS


# -- cocbot ranked --------------------------------------------------------------------------


def look(monkeypatch, capsys, **change):
    clock = FakeClock()
    sim = RankedSim(clock, used=3, total=12)
    for name, value in change.items():
        setattr(sim, name, value)
    wire(monkeypatch, sim)
    config = load_config(REPO_ROOT / "config" / "default.toml")
    monkeypatch.setattr(ranked_cli, "dump_saver", lambda _dir: lambda _frame, _label: None)
    code = ranked_cli.cmd_ranked(
        arguments("ranked", "--look"), config, quick_classifier(), lambda: sim,
        lambda _what: nullcontext(), sim.sleep, clock,
    )  # fmt: skip
    assert sim.bad == [] and [state for state, _ in sim.taps] == ["village", "attack_menu"]
    assert sim.state == "village" and sim.fights == 0
    return code, capsys.readouterr().out


def test_a_look_reads_the_card_and_goes_home(monkeypatch, capsys):
    assert look(monkeypatch, capsys) == (0, "ranked: open used=3 total=12 left=9\n")


@pytest.mark.parametrize(
    ("change", "code", "words"),
    [
        ({"signed_up": False}, 0, "ranked: sign_up"),
        ({"used": 12}, 0, "ranked: none_left used=12 total=12"),
        ({"unreadable": True}, 5, "ranked: unknown"),
    ],
)
def test_a_look_says_what_else_the_card_shows(monkeypatch, capsys, change, code, words):
    found, out = look(monkeypatch, capsys, **change)
    assert found == code and out.startswith(words)


def test_saved_pictures_are_read_without_the_game(tmp_path, capsys):
    for name, frame in (("menu", menu()), ("window", window())):
        cv2.imwrite(str(tmp_path / f"{name}.png"), frame)
    args = arguments("ranked", "--read", str(tmp_path / "menu.png"), str(tmp_path / "window.png"))
    config = load_config(REPO_ROOT / "config" / "default.toml")
    assert ranked_cli.cmd_ranked(args, config, None, None, None, None, None) == 0
    out = capsys.readouterr().out
    assert "ranked: open used=0 total=12 left=12" in out and "full=True" in out
    missing = arguments("ranked", "--read", str(tmp_path / "x.png"))
    with pytest.raises(InputError):
        ranked_cli.cmd_ranked(missing, config, None, None, None, None, None)


# -- the taps on pictures of the real game ------------------------------------------------------


class Still:
    """A device that shows one picture."""

    size = SIZE

    def __init__(self, frame) -> None:
        self.frame, self.taps = frame, []

    def screenshot(self):
        return self.frame

    def tap(self, point) -> None:
        self.taps.append(point)


@pytest.mark.parametrize(
    ("frame", "button", "sent"),
    [
        (menu(), "ranked_match", True),
        (menu("card_sign_up"), "ranked_match", False),
        (window(), START, True),
        (window(title=False), START, False),
        (window(spells="army_spells_10"), START, False),
    ],
)
def test_the_two_taps_that_count_need_the_right_picture(frame, button, sent):
    device = Still(frame)
    tapper = RankedTapper(
        device, quick_classifier(), ranked_buttons(shipped_scout_layout()), lambda: 0.0, 1.0
    )
    assert tapper.press(button)[0] is sent and bool(device.taps) is sent
