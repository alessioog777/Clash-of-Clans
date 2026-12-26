"""Key 3 of the panel: the enemy page, the jobs behind it and the bot of before."""

import io
import json
from argparse import Namespace
from datetime import datetime

import pytest
from test_panel import NOW, World

from cocbot import cli
from cocbot.control import make_control
from cocbot.control_files import (
    STATE_FILE,
    ControlAction,
    Phase,
    new_id,
    read_request,
    read_state,
)
from cocbot.panel import Panel, run_panel
from cocbot.panel_clan import ClanDesk, Stage
from cocbot.panel_input import Click, Wheel
from cocbot.panel_keys import CTRL_C, ESC
from cocbot.panel_log import LogTail
from cocbot.panel_run import FOREIGN_AFTER_S, HARD_STOP_S, Mode, RunStatus
from cocbot.war_files import (
    ListPhase,
    TargetCode,
    TargetResult,
    WarBase,
    WarList,
    read_list,
    read_pick,
    write_list,
    write_result,
)

FARM = "--attack --upgrade --items --research"


class Screen:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def open(self) -> None: ...

    def close(self) -> None: ...

    def paint(self, lines, *, urgent=False) -> None:
        self.lines = [line.text for line in lines]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def row(self, text: str) -> int:
        return next(y for y, line in enumerate(self.lines) if text in line)


class Rig:
    def __init__(self, directory, *, desk: bool = True, size=(80, 40)) -> None:
        self.world = World(directory)
        self.directory = directory
        self.screen = Screen()
        self.mouse: list[bool] = []
        # What happens while the panel waits, and for how long it did.
        self.while_asleep = lambda: None
        self.slept = 0.0
        self.desk = (
            ClanDesk(
                self.world.runs, directory,
                mouse=lambda on: self.mouse.append(on) or on, wall=lambda: self.world.now,
                sleep=self.sleep,
            )
            if desk
            else None
        )  # fmt: skip
        self.panel = Panel(
            self.world.runs, LogTail(directory / "cocbot.log"), self.screen, desk=self.desk,
            size=lambda: size, clock=lambda: self.world.now,
            now=lambda: datetime.fromtimestamp(self.world.now),
        )  # fmt: skip
        self.panel.refresh()

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.world.now += seconds
        self.while_asleep()

    def key(self, *events) -> str:
        for event in events:
            self.world.now += 1
            self.panel.event(event)
        return self.screen.text

    def look(self) -> str:
        self.world.now += 1
        self.panel.refresh()
        return self.screen.text

    def bot(self, phase=Phase.RUNNING, args=FARM, **more):
        """A bot of the user goes on."""
        self.run = self.world.state(phase, args=args, **more)
        self.panel.refresh()

    def bot_ends(self) -> str:
        request = read_request(self.directory)
        self.world.state(Phase.STOPPED, run_id=self.run.run_id, reason="control",
                         request_id=request.id)  # fmt: skip
        return self.look()

    def job_runs(self):
        self.job = self.world.state(war=True, attack=False, since=self.world.now)
        self.panel.refresh()

    def job_ends(self, end: str = "done") -> str:
        self.world.state(Phase.STOPPED, war=True, attack=False, reason=f"war:{end}")
        self.world.child.code = 0
        return self.look()

    def listed(self, stars=2) -> WarList:
        """The list job does its work and ends."""
        self.job_runs()
        war = WarList(
            new_id(), "0" * 64, self.world.now, ListPhase.UNKNOWN, None, False, True,
            tuple(WarBase(n, stars, f"Gegner{n}") for n in range(1, 11)),
        )  # fmt: skip
        write_list(self.directory, war)
        self.job_ends()
        return war

    def looked(self, code=TargetCode.FOUND, end="done") -> str:
        self.job_runs()
        pick = read_pick(self.directory)
        result = TargetResult(pick.id, code, self.world.now, pick.number)
        assert write_result(self.directory, pick.list_id, result)
        return self.job_ends(end)

    @property
    def started(self) -> list[list[str]]:
        return [argv[4:] for argv in self.world.started]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_the_whole_way_with_a_bot_that_runs(rig):
    rig.bot()
    assert "The bot finishes up" in rig.key("3")
    assert read_request(rig.directory).action is ControlAction.STOP
    assert rig.started == [] and rig.mouse == [True]
    assert "Reading all enemies" in rig.bot_ends()
    assert rig.started == [["war", "--list"]]
    rig.listed()
    text = rig.screen.text
    assert all(f"Gegner{n}" in text for n in range(1, 11)) and "PREVIEW" in text
    assert "[W] let the bot carry on" in text
    # Nothing is chosen until the user has said yes.
    assert read_pick(rig.directory) is None
    assert "Look at no. 4" in rig.key("4", "\r") and read_pick(rig.directory) is None
    assert "Looking for no. 4" in rig.key("j")
    pick = read_pick(rig.directory)
    assert pick.number == 4 and rig.started[1:] == [["war", "--target", pick.id]]
    text = rig.looked()
    assert "No. 4 is found" in text and "does not attack" in text
    # No automatic restart, however long it takes.
    for _ in range(5):
        rig.look()
    assert len(rig.started) == 2
    rig.key("w")
    assert rig.started[2:] == [["run", *FARM.split()]]
    assert rig.desk.page is None and rig.mouse == [True, False]
    rig.bot()
    assert rig.desk.earlier is None


def test_a_click_chooses_and_a_click_on_yes_confirms(rig):
    rig.key("3")
    rig.listed()
    rig.key(Wheel(1), Click(12, rig.screen.row("Gegner7")))
    assert "no. 7" in rig.screen.text and read_pick(rig.directory) is None
    rig.key(Click(2, rig.screen.row("[Y] yes")))
    assert read_pick(rig.directory).number == 7


def test_clicks_and_the_wheel_do_nothing_in_the_menu(rig):
    rig.bot()
    before = rig.screen.text
    rig.key(Click(3, rig.screen.row("[1] Betreuen")), Wheel(1))
    assert rig.started == [] and rig.screen.lines[1:3] == before.splitlines()[1:3]
    assert rig.mouse == []


def test_leaving_while_the_bot_still_works_takes_the_stop_back(rig):
    rig.bot()
    rig.key("3")
    assert "macht weiter wie vorher" in rig.key(ESC)
    assert read_request(rig.directory).action is ControlAction.RESUME
    for _ in range(3):
        rig.look()
    assert rig.started == [] and rig.mouse == [True, False]
    # The stop was faster: then the way back is offered.
    assert "[W] Bot weiterlaufen lassen (Farmen)" in rig.bot_ends()
    rig.key("w")
    assert rig.started == [["run", *FARM.split()]]


def test_a_paused_bot_is_paused_again(rig):
    rig.bot(Phase.PAUSED)
    rig.key("3", ESC)
    assert read_request(rig.directory).action is ControlAction.PAUSE


def test_a_stop_the_user_had_ordered_before_stays(rig):
    rig.bot()
    rig.key("s")
    first = read_request(rig.directory)
    assert "bleibt bestellt" in rig.key("3", ESC)
    assert read_request(rig.directory) == first


def test_a_bot_that_does_not_react_can_still_be_ended(rig):
    rig.bot()
    rig.key("3")
    rig.world.now += HARD_STOP_S
    assert "[Esc], then [H]" in rig.look()
    rig.key(ESC)
    assert read_request(rig.directory).action is ControlAction.STOP
    rig.key("h", "j")
    assert len(rig.world.ended) == 1


@pytest.mark.parametrize("stage", ["list", "target"])
@pytest.mark.parametrize("said_who_it_is", [True, False])
def test_leaving_during_a_job_ends_the_job_and_offers_the_bot(rig, stage, said_who_it_is):
    rig.bot()
    rig.key("3")
    rig.bot_ends()
    if stage == "target":
        rig.listed()
        rig.key("4", "\r", "j")
    old = read_request(rig.directory)
    if said_who_it_is:
        rig.job_runs()
    assert "hört auf" in rig.key(CTRL_C)
    if not said_who_it_is:
        assert read_request(rig.directory) == old
        rig.job_runs()
    request = read_request(rig.directory)
    assert (request.run_id, request.action) == (rig.job.run_id, ControlAction.STOP)
    rig.look()
    assert read_request(rig.directory) == request, "asked once"
    assert "hört gerade auf" in rig.key("3") and rig.desk.page is None
    started = len(rig.started)
    assert "[W] Bot weiterlaufen lassen (Farmen)" in rig.job_ends("stopped")
    assert len(rig.started) == started


def test_the_page_after_the_job_leaves_the_bot_standing_and_says_so(rig):
    rig.bot()
    rig.key("3")
    rig.bot_ends()
    rig.listed()
    text = rig.key(ESC)
    assert "Der Bot steht still" in text and "[W] Bot weiterlaufen lassen (Farmen)" in text
    rig.key("1")
    rig.bot(args="--upgrade", attack=False)
    rig.world.state(Phase.STOPPED, reason="control")
    assert "[W]" not in rig.look()


def test_a_start_that_fails_keeps_the_offer(rig):
    rig.bot()
    rig.key("3")
    rig.bot_ends()
    rig.listed()
    rig.key("w")
    rig.world.child.code = 3
    assert "Start fehlgeschlagen" in rig.look() and "[W] Bot weiterlaufen" in rig.screen.text


def test_without_a_bot_there_is_nothing_to_go_on_with(rig):
    rig.key("3")
    assert rig.started == [["war", "--list"]]
    rig.listed()
    assert "[W]" not in rig.screen.text
    rig.key("w")
    assert len(rig.started) == 1 and rig.desk.page is not None


@pytest.mark.parametrize(
    ("end", "text"),
    [
        ("no_button", "no war button"),
        ("unreadable", "could not read the war map"),
        ("stuck", "did not find the way"),
        ("lost", "was cancelled"),
    ],
)
def test_no_list_says_why_and_shows_no_older_one(rig, end, text):
    rig.key("3")
    rig.listed()
    rig.key("r")
    rig.job_runs()
    shown = rig.job_ends(end)
    assert text in shown and "Gegner1" not in shown


def test_a_job_that_did_not_get_home_says_so_above_its_result(rig):
    rig.key("3")
    rig.listed()
    rig.key("4", "\r", "j")
    assert "did not find the way" in rig.looked(end="stuck")


def test_the_result_of_another_pick_is_not_shown(rig):
    rig.key("3")
    war = rig.listed()
    other = TargetResult(new_id(), TargetCode.FOUND, rig.world.now, 9)
    rig.key("4", "\r", "j")
    rig.job_runs()
    write_result(rig.directory, war.list_id, other)
    text = rig.job_ends("unreadable")
    assert "No result" in text and "is found" not in text


def test_nothing_is_started_while_something_else_has_the_game(rig):
    rig.key("3")
    rig.listed()
    rig.key("4", "\r")
    rig.world.state(attack=True)
    rig.panel.refresh()
    assert "The game is busy" in rig.key("j")
    assert "The game is busy" in rig.key("r")
    assert len(rig.started) == 1 and read_pick(rig.directory) is None


def test_another_command_instead_of_the_bot_ends_the_waiting(rig):
    rig.bot()
    rig.key("3")
    rig.world.state(Phase.STOPPED, run_id=rig.run.run_id, reason="control")
    rig.world.locked = True
    rig.look()
    rig.world.now += FOREIGN_AFTER_S
    assert "Another copy of the bot" in rig.look()
    assert rig.desk.stage is Stage.READY and rig.started == []


def test_a_pick_that_cannot_be_written_starts_nothing(rig, monkeypatch):
    rig.key("3")
    rig.listed()

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("cocbot.panel_clan.write_pick", broken)
    assert "That did not work" in rig.key("4", "\r", "j")
    assert len(rig.started) == 1


def test_a_dry_run_panel_has_no_clan_war(tmp_path):
    rig = Rig(tmp_path, desk=False)
    assert "Im Probelauf" in rig.key("3")
    assert rig.started == []


def test_a_panel_that_breaks_down_undoes_what_the_page_did(rig):
    rig.bot()

    def wait(_seconds):
        if rig.desk.page is None:
            return "3"
        raise RuntimeError("the console is gone")

    with pytest.raises(RuntimeError):
        run_panel(rig.panel, rig.screen, wait)
    assert read_request(rig.directory).action is ControlAction.RESUME
    assert rig.mouse == [True, False]


# -- what kind of run it was -----------------------------------------------------------------


def _state_of(directory, *argv):
    args = cli.build_parser().parse_args(["run", *argv])
    with make_control(directory, args) as control:
        return control.state


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("--attack", "--upgrade", "--items", "--army", "--research", "--night"),
        ("--upgrade", "--night"),
        ("--attack", "--dry-run", "--max-ticks", "9"),
    ],
)
def test_exactly_the_same_switches_are_started_again(rig, argv):
    state = _state_of(rig.directory, *argv)
    rig.world.state(args=state.args, attack=state.attack, night=state.night, dry_run=state.dry_run)
    earlier = rig.world.runs.earlier()
    rig.world.runs.start_again(earlier)
    expected = [word for word in argv if word not in ("--max-ticks", "9")]
    # A run from before "--night-farm" gets what its mode has today.
    expected += ["--night-farm"] if "--night" in argv else []
    assert sorted(rig.started[0]) == sorted(["run", *expected])


def test_an_older_bot_is_started_again_by_what_its_state_says(rig):
    rig.world.state(attack=True, night=True)
    path = rig.directory / STATE_FILE
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["args"], saved["war"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert read_state(rig.directory).args is None
    earlier = rig.world.runs.earlier()
    assert earlier.title == "Farmen + Nachtwelt"
    assert earlier.flags == (*Mode.FARM.flags(army=True), "--night")


def test_switches_that_are_not_known_are_never_passed_on(rig):
    rig.world.state(args="--attack --max-ticks", attack=False)
    assert rig.world.runs.earlier().flags == Mode.CARE.flags(army=True)


def test_a_job_of_the_war_is_no_run_to_go_on_with(rig):
    rig.world.state(war=True, attack=False)
    view = rig.world.runs.look()
    assert (view.mode, view.status) == (Mode.WAR, RunStatus.RUNNING)
    assert rig.world.runs.earlier() is None
    with pytest.raises(ValueError):
        Mode.WAR.flags(army=False)


def test_the_commands_of_the_page_are_known_to_cocbot(rig):
    for argv in (["war", "--list"], ["war", "--target", new_id()]):
        assert isinstance(cli.build_parser().parse_args(argv), Namespace)


def test_the_plain_output_works_without_a_mouse(tmp_path):
    from cocbot.panel_view import PlainPainter

    world, out = World(tmp_path), io.StringIO()
    panel = Panel(world.runs, LogTail(tmp_path / "x.log"), PlainPainter(out),
                  desk=ClanDesk(world.runs, tmp_path, wall=lambda: world.now),
                  size=lambda: (80, 40), clock=lambda: world.now)  # fmt: skip
    panel.refresh()
    panel.event("3")
    assert "Reading all enemies" in out.getvalue() and world.started
    assert read_list(tmp_path) is None and NOW > 0
