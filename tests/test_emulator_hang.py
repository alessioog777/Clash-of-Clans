"""An emulator that runs but shows no window any more is ended once, and only then."""

import pytest
from fakes import CLOSED_TITLE, FakeWindow, FakeWindowApi

from cocbot.emulator_hang import EmulatorHang, past_a_hang
from cocbot.errors import GameLaunchTimeout, ToolNotFoundError
from cocbot.proc import CommandResult
from cocbot.window import GameWindow
from cocbot.window_game import WindowGame


class Pc:
    """Runs tasklist, taskkill and the launcher. The game shows up once ``hung`` is gone."""

    def __init__(self, pids, api=None, *, stays=False, broken=False):
        self.pids, self.api = set(pids), api
        self.hung, self.stays, self.broken = set(pids), stays, broken
        self.killed, self.launches = [], 0

    def __call__(self, argv, _timeout_s):
        tool = argv[0].replace("\\", "/").rsplit("/", 1)[-1]
        out = b""
        if tool == "tasklist.exe":
            if self.broken:
                raise ToolNotFoundError("x")
            rows = [f'"crosvm.exe","{pid}","Console","1","9.100 K"' for pid in sorted(self.pids)]
            out = "\r\n".join(rows or ["INFO: No tasks are running"]).encode()
        elif tool == "taskkill.exe":
            self.killed += [int(value) for value in argv if value.isdigit()]
            if not self.stays:
                self.pids -= set(self.killed)
        else:
            self.launches += 1
            if not self.pids:
                self.pids = {900}
            if self.api is not None and not self.hung & self.pids:
                self.api.appear_after(1)
        return CommandResult(tuple(argv), 0, out, b"", 0.0)


def game_on(pc, config, clock, api, windows=list):
    window = GameWindow(api, config.window, sleep=clock.sleep)
    hang = EmulatorHang(pc, 5.0, windows)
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


def closed():
    return FakeWindowApi([FakeWindow(title=CLOSED_TITLE, visible=False)])


def test_a_hung_emulator_is_ended_and_the_game_started_again(window_config, clock):
    api = closed()
    pc = Pc({11, 12}, api)
    game = game_on(pc, window_config, clock, api)
    game.launch()
    assert game.is_running() and pc.killed == [11, 12] and pc.launches == 2


def test_a_normal_start_ends_nothing(window_config, clock):
    api = closed()
    pc = Pc((), api)
    game_on(pc, window_config, clock, api).launch()
    assert pc.killed == [] and pc.launches == 1


@pytest.mark.parametrize(
    ("pids", "options", "windows"),
    [
        ((), {}, []),  # it has only just come up: slow, not hung
        ({11}, {}, [5]),  # another game is open in it
        ({11}, {"broken": True}, []),
    ],
)
def test_it_is_left_alone(window_config, clock, pids, options, windows):
    pc = Pc(pids, **options)
    game = game_on(pc, window_config, clock, closed(), lambda: windows)
    with pytest.raises(GameLaunchTimeout):
        game.launch()
    assert pc.killed == [] and pc.launches == 1


def test_no_second_try_when_it_cannot_be_ended(window_config, clock):
    pc = Pc({11}, stays=True)
    with pytest.raises(GameLaunchTimeout):
        game_on(pc, window_config, clock, closed()).launch()
    assert pc.killed == [11] and pc.launches == 1


def test_other_errors_and_a_missing_helper_pass_through():
    def fail():
        raise GameLaunchTimeout("x")

    with pytest.raises(GameLaunchTimeout):
        past_a_hang(None, fail, lambda: None)
