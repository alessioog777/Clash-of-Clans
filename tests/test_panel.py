"""The control terminal: keys, screen, the run behind it. Nothing here starts a bot."""

import io
import json
import logging
import signal
import sys
import time
from datetime import datetime

import pytest

from cocbot import cli
from cocbot.control_files import (
    CONTROL_FILE,
    STATE_FILE,
    ControlAction,
    Phase,
    RunState,
    new_id,
    read_request,
    write_request,
    write_state,
)
from cocbot.lock import InputLock, is_held
from cocbot.panel import Panel, run_panel
from cocbot.panel_keys import CTRL_C, ESC, Ask, Do, press
from cocbot.panel_log import LogTail
from cocbot.panel_run import (
    FOREIGN_AFTER_S,
    HARD_STOP_S,
    OUTPUT_FILE,
    Mode,
    Runs,
    RunStatus,
    RunView,
)
from cocbot.panel_status import Status
from cocbot.panel_view import AnsiPainter, Line, PlainPainter, Style, duration, render
from cocbot.proc import CommandResult, start_detached

NOW = 1_800_000_000.0
STOPPED = RunView(RunStatus.STOPPED)
FOREIGN = RunView(RunStatus.FOREIGN)
STARTING = RunView(RunStatus.STARTING, Mode.CARE)


def going(status=RunStatus.RUNNING, mode=Mode.FARM, waiting=None, waited=0.0) -> RunView:
    return RunView(status, mode, since=NOW, pid=77, waiting=waiting, waiting_s=waited)


OVERDUE = going(waiting=ControlAction.STOP, waited=HARD_STOP_S)


# -- keys ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "view", "do", "mode"),
    [
        ("1", STOPPED, Do.START, Mode.CARE),
        ("2", STOPPED, Do.START, Mode.FARM),
        ("3", STOPPED, Do.WAR, None),
        ("3", going(), Do.WAR, None),
        ("3", going(RunStatus.PAUSED), Do.WAR, None),
        ("3", going(mode=Mode.WAR), Do.NOTHING, None),
        ("3", STARTING, Do.NOTHING, None),
        ("3", FOREIGN, Do.NOTHING, None),
        ("p", going(mode=Mode.WAR), Do.NOTHING, None),
        ("s", going(mode=Mode.WAR), Do.STOP, None),
        ("w", STOPPED, Do.NOTHING, None),
        ("4", STOPPED, Do.START, Mode.NIGHT),
        ("4", going(), Do.SWITCH, Mode.NIGHT),
        ("4", going(mode=Mode.NIGHT), Do.NOTHING, None),
        ("2", going(mode=Mode.NIGHT), Do.SWITCH, Mode.FARM),
        ("1", going(), Do.SWITCH, Mode.CARE),
        ("2", going(), Do.NOTHING, None),
        ("2", going(RunStatus.PAUSED), Do.RESUME, None),
        ("2", OVERDUE, Do.SWITCH, Mode.FARM),
        ("1", STARTING, Do.NOTHING, None),
        ("2", FOREIGN, Do.NOTHING, None),
        ("P", going(), Do.PAUSE, None),
        ("p", going(RunStatus.PAUSED), Do.RESUME, None),
        ("p", going(waiting=ControlAction.PAUSE), Do.RESUME, None),
        ("p", going(waiting=ControlAction.STOP), Do.RESUME, None),
        ("p", STOPPED, Do.NOTHING, None),
        ("p", FOREIGN, Do.NOTHING, None),
        ("s", going(), Do.STOP, None),
        ("s", going(RunStatus.PAUSED), Do.STOP, None),
        ("s", going(waiting=ControlAction.STOP), Do.STOP, None),
        ("s", STOPPED, Do.FORGET_SWITCH, None),
        ("q", STOPPED, Do.LEAVE, None),
        ("q", FOREIGN, Do.LEAVE, None),
        ("x", going(), Do.NOTHING, None),
    ],
)
def test_what_a_key_orders(key, view, do, mode):
    order = press(key, Ask.NONE, view)
    assert (order.do, order.mode, order.ask) == (do, mode, Ask.NONE)


def test_the_night_village_is_refused_while_the_config_switches_it_off():
    for view in (STOPPED, going()):
        order = press("4", Ask.NONE, view, night=False)
        assert order.do is Do.NOTHING and "in der config ausgeschaltet" in order.message
        assert press("2", Ask.NONE, STOPPED, night=False).do is Do.START


@pytest.mark.parametrize("key", ["q", CTRL_C])
def test_leaving_asks_whether_the_bot_goes_on(key):
    order = press(key, Ask.NONE, going())
    assert (order.do, order.ask) == (Do.NOTHING, Ask.LEAVE)
    assert press("j", Ask.LEAVE, going()).do is Do.LEAVE
    assert press("n", Ask.LEAVE, going()).do is Do.STOP_AND_LEAVE
    assert press(ESC, Ask.LEAVE, going()).ask is Ask.NONE
    for held in (going(RunStatus.PAUSED), going(waiting=ControlAction.STOP)):
        assert press("j", Ask.LEAVE, held).do is Do.GO_ON_AND_LEAVE
        assert press(CTRL_C, Ask.LEAVE, held).do is Do.LEAVE
    other = press("1", Ask.LEAVE, going())
    assert (other.do, other.ask) == (Do.NOTHING, Ask.LEAVE)


def test_a_hard_stop_is_offered_late_and_asked_for():
    early = going(waiting=ControlAction.STOP, waited=HARD_STOP_S - 1)
    assert press("h", Ask.NONE, early).ask is Ask.NONE
    late_pause = going(waiting=ControlAction.PAUSE, waited=HARD_STOP_S)
    assert press("h", Ask.NONE, late_pause).ask is Ask.NONE
    order = press("h", Ask.NONE, OVERDUE)
    assert (order.do, order.ask) == (Do.NOTHING, Ask.HARD_STOP)
    assert press("j", Ask.HARD_STOP, OVERDUE).do is Do.HARD_STOP
    assert press("j", Ask.HARD_STOP, going()).do is Do.NOTHING
    assert press("n", Ask.HARD_STOP, OVERDUE).do is Do.NOTHING


# -- the run -------------------------------------------------------------------------------


def test_the_flags_of_the_modes_are_known_to_cocbot_run():
    assert Mode.CARE.flags(army=True) == ("--upgrade", "--items", "--research")
    farm = Mode.FARM.flags(army=True)
    assert farm == ("--attack", "--upgrade", "--items", "--research", "--army")
    assert "--army" not in Mode.FARM.flags(army=False)
    args = cli.build_parser().parse_args(["run", *farm])
    assert args.attack and args.upgrade and args.items and args.research and args.army


def test_the_night_village_has_no_attacks_at_home():
    flags = Mode.NIGHT.flags(army=True)
    args = cli.build_parser().parse_args(["run", *flags])
    assert args.night and args.upgrade and args.items and args.research
    assert not args.attack and not args.army
    for mode in (Mode.CARE, Mode.FARM):
        assert "--night" not in mode.flags(army=True)


class FakeChild:
    pid = 5

    def __init__(self) -> None:
        self.code: int | None = None

    def poll(self) -> int | None:
        return self.code


class World:
    """The project folder, the lock and the processes as the panel sees them."""

    def __init__(self, directory) -> None:
        self.directory = directory
        self.now = NOW
        self.locked = False
        self.alive = True
        self.started: list[list[str]] = []
        self.child = FakeChild()
        self.ended: list[tuple[int, int]] = []
        self.command_line = b'"C:\\x\\python.exe" -m cocbot run --attack'
        self.runs = Runs(
            directory,
            directory,
            self._run,
            army=True,
            spawn=self._spawn,
            held=lambda _dir: self.locked,
            end=lambda pid, sig: self.ended.append((pid, sig)),
            alive=lambda _pid: self.alive,
            clock=lambda: self.now,
        )

    def _spawn(self, argv, _cwd, _output):
        self.started.append(argv)
        self.child = FakeChild()
        return self.child

    def _run(self, argv, _timeout):
        return CommandResult(tuple(argv), 0, self.command_line, b"", 0.1)

    def state(self, phase=Phase.RUNNING, **changes) -> RunState:
        self.locked = phase is not Phase.STOPPED
        values = {"run_id": new_id(), "pid": 77, "since": self.now, "attack": True,
                  "dry_run": False, "phase": phase} | changes  # fmt: skip
        state = RunState(**values)
        write_state(self.directory, state)
        return state


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_run_that_goes_on_is_found_with_its_open_request(world, tmp_path):
    state = world.state(Phase.PAUSED, attack=False)
    view = world.runs.look()
    assert (view.status, view.mode, view.pid) == (RunStatus.PAUSED, Mode.CARE, 77)
    assert view.waiting is None
    assert world.runs.request(ControlAction.STOP) is True
    request = read_request(tmp_path)
    assert (request.run_id, request.action) == (state.run_id, ControlAction.STOP)
    world.now += HARD_STOP_S
    view = world.runs.look()
    assert (view.waiting, view.heard, view.overdue) == (ControlAction.STOP, False, True)
    world.state(run_id=state.run_id, request_id=request.id, request_done=False)
    assert world.runs.look().heard is True
    world.state(run_id=state.run_id, request_id=request.id, request_done=True)
    assert world.runs.look().waiting is None


def test_a_night_run_is_shown_as_one_and_an_older_state_is_still_read(world, tmp_path):
    world.state(attack=False, night=True)
    assert world.runs.look().mode is Mode.NIGHT
    path = tmp_path / STATE_FILE
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["night"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert world.runs.look().mode is Mode.CARE


@pytest.mark.parametrize("mode", Mode)
def test_every_mode_has_a_name_on_the_screen(mode):
    lines = render(going(mode=mode), Status(), datetime.fromtimestamp(NOW))
    assert any(f"Modus        {mode.title}" in line.text for line in lines)


def test_a_request_for_an_earlier_run_is_not_shown(world, tmp_path):
    world.state()
    write_request(tmp_path, new_id(), ControlAction.STOP, NOW)
    assert world.runs.look().waiting is None


@pytest.mark.parametrize(
    ("phase", "reason", "text"),
    [
        (Phase.STOPPED, "control", "sauber gestoppt"),
        (Phase.STOPPED, "WatchdogGaveUp: x", "aufgegeben"),
        (Phase.STOPPED, "VisionError: x", "mit einem Fehler beendet: VisionError: x"),
        (Phase.RUNNING, "", "unerwartet beendet"),
    ],
)
def test_why_the_last_run_ended(world, phase, reason, text):
    world.state(phase, reason=reason)
    world.locked = False
    view = world.runs.look()
    assert view.status is RunStatus.STOPPED
    assert view.ended.startswith(text)
    assert view.pid is None
    assert text != "sauber gestoppt" or world.runs.request(ControlAction.STOP) is False


def test_a_command_without_control_is_foreign(world):
    world.state(Phase.STOPPED, reason="control")
    world.locked = True
    assert world.runs.look().status is RunStatus.STARTING  # a run gives its lock back
    world.now += FOREIGN_AFTER_S
    assert world.runs.look().status is RunStatus.FOREIGN


def test_a_start_that_fails_shows_its_error(world, tmp_path):
    world.state(Phase.STOPPED, reason="control")
    world.now += 100
    world.runs.start(Mode.FARM)
    assert world.started == [
        [sys.executable, "-m", "cocbot", "--quiet", "run", *Mode.FARM.flags(army=True)]
    ]  # fmt: skip
    assert world.runs.look() == RunView(RunStatus.STARTING, Mode.FARM, False, world.now)
    (tmp_path / OUTPUT_FILE).write_bytes(b"INFO x: y\r\nerror: no game window\r\nbye\r\n")
    world.child.code = 3
    assert world.runs.look() == RunView(
        RunStatus.STOPPED, ended="Start fehlgeschlagen: no game window"
    )


@pytest.mark.parametrize(
    ("command_line", "pid", "ended"),
    [
        (b'"C:\\x\\python.exe" -m cocbot run --attack', 77, True),
        (b'"C:\\x\\python.exe" "C:\\y\\cocbot.exe" run', 77, True),
        (b"C:\\Windows\\notepad.exe run", 77, False),
        (b'"C:\\x\\python.exe" -m cocbot scout', 77, False),
        (b'"C:\\x\\python.exe" -m cocbot --quiet war --list', 77, True),
        (b'"C:\\x\\python.exe" -m cocbot --quiet war --target 0a', 77, True),
        (b'"C:\\x\\python.exe" -m cocbot war --look', 77, False),
        (b'"C:\\x\\python.exe" -m cocbot war-plan --member 3 --enemy 9 --friend', 77, True),
        (b'"C:\\x\\python.exe" -m cocbot war-plan --profile a.png', 77, False),
        (b"", 77, False),
        (b"python -m cocbot run", 78, False),
    ],
)
def test_a_hard_stop_ends_only_a_cocbot_run(world, command_line, pid, ended):
    world.state()
    world.command_line = command_line
    assert world.runs.hard_stop(pid) is ended
    assert world.ended == ([(77, signal.SIGTERM)] if ended else [])


def test_looking_at_the_lock_does_not_take_it(tmp_path):
    assert is_held(tmp_path) is False
    with InputLock(tmp_path, "testing"):
        assert is_held(tmp_path) is True
    assert is_held(tmp_path) is False


def test_a_detached_process_writes_into_its_file(tmp_path):
    code = "import sys; print(sys.argv[1]); sys.exit(3)"
    out = tmp_path / "logs" / "out.log"
    child = start_detached([sys.executable, "-c", code, "hello"], tmp_path, out)
    until = time.monotonic() + 30
    while child.poll() is None and time.monotonic() < until:
        time.sleep(0.05)
    assert child.poll() == 3
    assert out.read_text().strip() == "hello"


# -- the screen ----------------------------------------------------------------------------


def text(lines) -> str:
    return "\n".join(line.text for line in lines)


def test_the_screen_fits_every_window():
    status = Status()
    day = datetime.fromtimestamp(NOW).strftime("%Y-%m-%d %H:%M:%S,1 INFO cocbot.x: event=")
    status.feed([f"{day}resources gold=7000000 elixir=12 dark_elixir=3 gems=4"])
    status.feed([f"{day}menu_confirmed item={'x' * n} price=1 resource=gold" for n in range(90)])
    now = datetime.fromtimestamp(NOW + 65)
    for width in (40, 60, 200):
        for height in (12, 24, 40):
            lines = render(OVERDUE, status, now, ask=Ask.HARD_STOP, message="m" * 300,
                           capacity={"gold": 14000000}, width=width, height=height)  # fmt: skip
            assert len(lines) <= height
            assert max(len(line.text) for line in lines) <= min(width, 78)
    shown = text(render(going(), status, now, capacity={"gold": 14000000}))
    assert "Zustand      läuft seit 1 Min" in shown
    assert "Gold 7,0 Mio (50 %) | Elixier 12 | Dunkles 3 | Juwelen 4" in shown
    assert "[3] Clankrieg    alle Gegner zeigen" in shown and "(noch kein Angriff)" in shown
    assert "[H]" not in shown
    assert "[H] hart beenden" in text(render(OVERDUE, status, now))


def test_a_question_replaces_the_message():
    now = datetime.fromtimestamp(NOW)
    shown = text(render(going(), Status(), now, ask=Ask.LEAVE, message="hallo"))
    assert "Soll der Bot weiterlaufen?" in shown
    assert "hallo" not in shown
    assert "hallo" in text(render(going(), Status(), now, message="hallo"))


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(-5, "0 s"), (59.9, "59 s"), (60, "1 Min"), (7500, "2 Std 5 Min"), (90000, "1 Tag 1 Std")],
)
def test_durations(seconds, expected):
    assert duration(seconds) == expected


def test_the_painters():
    out = io.StringIO()
    AnsiPainter(out).paint([Line("a", Style.GOOD), Line("b")])
    assert out.getvalue() == "\x1b[H\x1b[32ma\x1b[0m\x1b[K\r\nb\x1b[K\x1b[J"
    out, clock = io.StringIO(), [0.0]
    plain = PlainPainter(out, lambda: clock[0])
    for at, urgent in ((0.0, False), (1.0, False), (2.0, True), (16.9, False), (17.0, False)):
        clock[0] = at
        plain.paint([Line(f"at {at}", Style.BAD)], urgent=urgent)
    assert out.getvalue().split("\n") == ["", "at 0.0", "", "at 2.0", "", "at 17.0", ""]


# -- everything together -------------------------------------------------------------------


def make_panel(world: World) -> Panel:
    return Panel(
        world.runs,
        LogTail(world.directory / "cocbot.log"),
        PlainPainter(io.StringIO()),
        size=lambda: (80, 40),
        clock=lambda: world.now,
        now=lambda: datetime.fromtimestamp(world.now),
    )


@pytest.fixture
def panel(world):
    return make_panel(world)


def test_switching_waits_for_the_clean_end_of_the_run(panel, world, tmp_path):
    state = world.state(attack=True)
    panel.refresh()
    panel.press("1")
    assert read_request(tmp_path).action is ControlAction.STOP
    panel.refresh()
    assert world.started == []
    world.state(Phase.STOPPED, run_id=state.run_id, reason="control")
    world.now += 1
    panel.refresh()
    assert [argv[4:] for argv in world.started] == [["run", *Mode.CARE.flags(army=True)]]
    panel.refresh()
    assert len(world.started) == 1
    assert panel.view.status is RunStatus.STARTING


def test_taking_back_the_stop_also_takes_back_the_switch(panel, world, tmp_path):
    state = world.state(attack=True)
    panel.refresh()
    panel.press("1")
    panel.press("p")
    assert read_request(tmp_path).action is ControlAction.RESUME
    world.state(Phase.STOPPED, run_id=state.run_id, reason="interrupt")
    panel.refresh()
    assert world.started == []


def test_changing_the_next_mode_keeps_the_first_stop_request(panel, world, tmp_path):
    world.state(attack=True)
    panel.refresh()
    panel.press("s")
    first = read_request(tmp_path)
    panel.press("1")
    assert read_request(tmp_path) == first
    assert panel.next_mode is Mode.CARE


def test_leaving_with_a_running_bot(panel, world, tmp_path):
    world.state()
    keys = iter(["q", "j"])
    run_panel(panel, PlainPainter(io.StringIO()), lambda _s: next(keys))
    assert panel.done
    assert not (tmp_path / CONTROL_FILE).exists()


def test_stopping_and_leaving_waits_for_the_end(panel, world, tmp_path):
    state = world.state()
    panel.refresh()
    panel.press("q")
    panel.press("n")
    assert read_request(tmp_path).action is ControlAction.STOP
    panel.refresh()
    assert not panel.done
    world.state(Phase.STOPPED, run_id=state.run_id, reason="control")
    panel.refresh()
    assert panel.done
    assert world.started == []


def test_a_hard_stop_needs_two_keys_and_drops_the_switch(panel, world):
    world.state()
    panel.refresh()
    panel.press("1")
    panel.press("h")
    assert world.ended == []
    world.now += HARD_STOP_S
    panel.refresh()
    panel.press("h")
    assert world.ended == []
    panel.press("j")
    assert world.ended == [(77, signal.SIGTERM)]
    assert panel.next_mode is None


def test_the_command_needs_a_console_and_never_opens_the_bots_log(
    tmp_path, monkeypatch, config, capsys
):
    from dataclasses import replace

    ours = replace(config, logging=replace(config.logging, dir=tmp_path))
    monkeypatch.setattr(cli, "load_config", lambda _path: ours)
    assert cli.main(["panel", "--terminal"]) == 1
    assert "needs a console window" in capsys.readouterr().err
    logging.getLogger("cocbot.panel").error("event=x")
    assert (tmp_path / "panel.log").is_file()
    assert not (tmp_path / "cocbot.log").exists()
