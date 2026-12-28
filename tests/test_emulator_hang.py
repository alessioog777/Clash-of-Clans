"""An emulator that runs but shows no window any more is ended once, and only then."""

import pytest
from fakes import CLOSED_TITLE, FakeWindow, FakeWindowApi

from cocbot.emulator_hang import ALREADY, EmulatorHang, past_a_hang
from cocbot.errors import GameLaunchTimeout, ToolNotFoundError
from cocbot.proc import CommandResult
from cocbot.window import GameWindow
from cocbot.window_game import WindowGame


class Pc:
    """Runs PowerShell, taskkill and the launcher. The game shows up once ``hung`` is gone."""

    def __init__(self, log, ages, api=None, *, stays=0, broken=False, says=ALREADY):
        self.log, self.ages, self.api = log, dict(ages), api
        self.hung, self.stays, self.broken, self.says = set(ages), stays, broken, says
        self.killed, self.launches = [], 0
        log.write_bytes(b"old: " + ALREADY)  # from a start before this one

    def __call__(self, argv, _timeout_s):
        tool = argv[0].replace("\\", "/").rsplit("/", 1)[-1]
        out = b""
        if tool == "powershell.exe":
            if self.broken:
                raise ToolNotFoundError("x")
            if self.killed and self.stays:
                self.stays -= 1
            elif self.killed:
                self.ages = {pid: age for pid, age in self.ages.items() if pid not in self.killed}
            out = "\r\n".join(f"{pid};{age}" for pid, age in self.ages.items()).encode()
        elif tool == "taskkill.exe":
            self.killed += [int(value) for value in argv if value.isdigit()]
        else:
            self.launches += 1
            if self.ages:
                self.log.write_bytes(self.log.read_bytes() + self.says)
            if self.api is not None and not self.hung & self.ages.keys():
                self.api.appear_after(1)
        return CommandResult(tuple(argv), 0, out, b"", 0.0)


def game_on(pc, config, clock, api, windows=list):
    window = GameWindow(api, config.window, sleep=clock.sleep)
    hang = EmulatorHang(pc, 5.0, windows, clock.sleep, pc.log)
    return WindowGame(
        window,
        config.game,
        config.window.launcher_path,
        pc,
        command_timeout_s=5.0,
        poll_interval_s=2.0,
        sleep=clock.sleep,
        clock=clock,
        hang=hang,
    )


@pytest.fixture
def service(tmp_path):
    return tmp_path / "Service.log"


def closed():
    return FakeWindowApi([FakeWindow(title=CLOSED_TITLE, visible=False)])


OLD = {11: 5000, 12: 4990}


@pytest.mark.parametrize("stays", [0, 3])
def test_a_hung_emulator_is_ended_and_the_game_started_again(window_config, clock, service, stays):
    api = closed()
    pc = Pc(service, OLD, api, stays=stays)
    game = game_on(pc, window_config, clock, api)
    game.launch()
    assert game.is_running() and pc.killed == [11, 12] and pc.launches == 2


def test_a_normal_start_ends_nothing(window_config, clock, service):
    api = closed()
    pc = Pc(service, {}, api)
    game_on(pc, window_config, clock, api).launch()
    assert pc.killed == [] and pc.launches == 1


@pytest.mark.parametrize(
    ("ages", "options", "windows"),
    [
        ({}, {}, []),
        # It boots slowly, and this is the second or third start that waits for it.
        ({11: 95}, {}, []),
        ({11: 5000, 12: 300}, {}, []),
        # The game was closed before: an update or a sign-in keeps the window away.
        (OLD, {"says": b"starting"}, []),
        (OLD, {}, [5]),  # another game is open in it
        (OLD, {"broken": True}, []),
    ],
)
def test_it_is_left_alone(window_config, clock, service, ages, options, windows):
    pc = Pc(service, ages, **options)
    game = game_on(pc, window_config, clock, closed(), lambda: windows)
    with pytest.raises(GameLaunchTimeout):
        game.launch()
    assert pc.killed == [] and pc.launches == 1


def test_no_second_try_when_it_cannot_be_ended(window_config, clock, service):
    pc = Pc(service, OLD, stays=99)
    with pytest.raises(GameLaunchTimeout):
        game_on(pc, window_config, clock, closed()).launch()
    assert pc.killed == [11, 12] and pc.launches == 1


def test_without_a_log_nothing_is_ended(window_config, clock, service):
    pc = Pc(service, OLD)
    hang = EmulatorHang(pc, 5.0, list, clock.sleep, service.with_name("none.log"))
    hang.before_start()
    assert not hang.end() and pc.killed == []


def test_other_errors_and_a_missing_helper_pass_through():
    def fail():
        raise GameLaunchTimeout("x")

    with pytest.raises(GameLaunchTimeout):
        past_a_hang(None, fail, lambda: None)
