"""Starting the game with a 16:10 screen, and the way back. No test touches a real screen."""

import ctypes
from dataclasses import replace

import pytest
from fakes import FakeRunner, FakeWindow, FakeWindowApi

from cocbot import cli, win32_place, window_game
from cocbot.config import parse_config
from cocbot.errors import (
    GameError,
    GameLaunchTimeout,
    NoScreenModeError,
    ScreenFixError,
    ScreenNotRestoredError,
    SessionLocked,
    WindowError,
    WrongShapeError,
)
from cocbot.events import is_fatal
from cocbot.geometry import Size
from cocbot.proc import CommandResult
from cocbot.screen_modes import (
    FILE,
    Mode,
    Shown,
    candidates,
    read_note,
)
from cocbot.window import GameWindow
from cocbot.window_fit import same_shape
from cocbot.window_format import WAKE_STEPS, ScreenFormat, Waker
from cocbot.window_game import WindowGame, WindowSession

SIZE = Size(1200, 750)
SMALL = Mode(1280, 800, 60, 32)
FULL_HD = Mode(1920, 1080, 60, 32)
WIDE = Mode(1680, 1050, 60, 32)
HWND = 0x5A0
USER = 7
A, B = "SCREEN_A", "SCREEN_B"


def screen(mode=FULL_HD, device=A, x=0, main=True) -> Shown:
    return Shown(device, x, 0, main, mode)


class FakeScreens:
    """``ScreenApi`` in memory. A change moves the screens beside it, as Windows does."""

    def __init__(self, *screens: Shown, modes=(FULL_HD, WIDE, SMALL)) -> None:
        self.now = {each.device: each for each in screens or (screen(),)}
        self.settings = tuple(self.now.values())
        self.offered = dict.fromkeys(self.now, list(modes))
        self.home = A
        self.calls: list[tuple] = []
        self.refused: set[Size] = set()
        self.stuck = False  # nothing goes back any more

    def shown(self):
        return tuple(self.now.values())

    def stored(self):
        return self.settings

    def modes(self, device):
        return self.offered[device]

    def of_window(self, _hwnd):
        return self.home

    def change(self, device, mode):
        self.calls.append(("change", device, mode.size))
        if mode.size in self.refused:
            raise WindowError("ChangeDisplaySettingsExW returned -2")
        self.now[device] = replace(self.now[device], mode=mode)
        for name, other in self.now.items():
            if other.x > 0:
                self.now[name] = replace(other, x=mode.width)

    def put(self, one):
        self.calls.append(("put", one.device, one.mode.size))
        if self.stuck:
            raise WindowError("ChangeDisplaySettingsExW returned -1")
        self.now[one.device] = one

    def reset(self):
        self.calls.append(("reset",))
        if not self.stuck:
            self.now = {each.device: each for each in self.settings}


class FakeWake:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.front = USER

    def foreground(self):
        return self.front

    def minimize(self, _hwnd):
        self.calls.append("minimize")
        self.front = USER

    def open_active(self, hwnd):
        self.calls.append("open")
        self.front = hwnd

    def show(self, _hwnd):
        self.calls.append("show")


class Rig:
    """The real session on fakes. The game takes the shape of ``asks`` when it is launched."""

    def __init__(self, config, clock, *, screens=None, running=True, allowed=True) -> None:
        self.screens = screens or FakeScreens()
        self.clock = clock
        self.folder = config.logging.dir
        self.api = FakeWindowApi([FakeWindow(surface=Size(1147, 645), visible=running)])
        self.shape = self.screens.now[A].mode.size
        self.api.surface_for = self._picture
        self.asks = A
        self.wake = FakeWake()
        self.guards: list[float] = []
        self.launch_code = 0
        self.appears = True
        self.launched_on: list[dict[str, Size]] = []
        self.at_launch = lambda: None
        fmt = ScreenFormat(
            self.screens, SIZE, self.folder, config.root, 90,
            guard=self._guard, sleep=clock.sleep, wall=clock,
        )  # fmt: skip
        window = GameWindow(self.api, config.window, sleep=clock.sleep, wide=not allowed)
        self.game = WindowGame(
            window, config.game, config.window.launcher_path, self._run,
            command_timeout_s=10, poll_interval_s=2, sleep=clock.sleep, clock=clock,
            shape=(fmt, Waker(self.wake, clock.sleep)) if allowed else None,
        )  # fmt: skip
        self.session = WindowSession(
            window, self.game, screenshot_retries=0, retry_backoff_s=1, sleep=clock.sleep
        )

    def _picture(self, client: Size) -> Size:
        return (
            client if same_shape(self.shape, SIZE) else Size(client.width, client.width * 9 // 16)
        )

    def _guard(self, path, _root, seconds):
        assert read_note(path).before == self.screens.shown()  # written before anything changes
        self.guards.append(seconds)

    def _run(self, argv, _timeout):
        self.launched_on.append({s.device: s.mode.size for s in self.screens.shown()})
        self.at_launch()
        if self.appears and not self.launch_code:
            self.shape = self.screens.now[self.asks].mode.size
            self.api.windows[0].surface = self._picture(self.api.windows[0].client)
            self.api.appear_after(2)
        return CommandResult(tuple(argv), self.launch_code, b"", b"", 0.0)

    def as_before(self) -> bool:
        return self.screens.shown() == self.screens.settings and not (self.folder / FILE).exists()


@pytest.fixture
def make(window_config, clock):
    return lambda **more: Rig(window_config, clock, **more)


# -- the choice of the mode -------------------------------------------------------------------


def test_the_nearest_mode_with_the_same_refresh_rate_comes_first():
    now = Mode(1920, 1080, 144, 32)
    modes = [
        FULL_HD, WIDE, Mode(1680, 1050, 144, 32), Mode(1280, 800, 143, 32),
        Mode(1920, 1200, 60, 32), Mode(1680, 1050, 144, 16), Mode(1050, 1680, 144, 32, 1),
    ]  # fmt: skip
    assert candidates(now, modes * 2, SIZE) == [
        Mode(1680, 1050, 144, 32), Mode(1280, 800, 143, 32), Mode(1920, 1200, 60, 32), WIDE,
    ]  # fmt: skip


# -- the way there ----------------------------------------------------------------------------


def test_a_game_of_the_wrong_shape_is_started_anew_and_the_screen_is_back(make):
    rig = make()
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}]
    assert rig.as_before() and rig.guards == [150]
    assert rig.screens.calls == [("change", A, WIDE.size), ("reset",)]
    assert rig.api.count("close") == 1
    assert tuple(rig.wake.calls) == WAKE_STEPS and rig.wake.front == USER
    assert rig.session.connect().size == SIZE


def test_the_screen_is_back_before_the_window_is_woken(make):
    rig = make()
    real = rig.wake.minimize
    seen = []
    rig.wake.minimize = lambda hwnd: (seen.append(rig.as_before()), real(hwnd))
    # The steps were bound when it was made.
    rig.game._shape = (rig.game._shape[0], Waker(rig.wake, rig.clock.sleep, ["minimize"]))
    rig.session.start()
    assert seen == [True]


def test_a_game_that_does_not_run_is_started_right_at_once(make):
    rig = make(running=False)
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}] and rig.api.count("close") == 0
    assert rig.as_before()


def test_every_later_restart_keeps_the_shape(make):
    rig = make()
    rig.session.start()
    rig.game.restart()
    rig.session.stop()
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}] * 3 and rig.as_before()


def test_without_the_permission_the_screen_stays_and_the_error_says_what_helps(make):
    rig = make(allowed=False)
    rig._picture = rig.api.surface_for = lambda client: Size(client.width, client.width * 2 // 3)
    rig.api.windows[0].surface = Size(1000, 667)
    rig.session.start()
    with pytest.raises(WrongShapeError, match="--fix-screen") as info:
        rig.session.connect()
    assert is_fatal(info.value) and rig.screens.calls == [] and rig.launched_on == []


def test_a_right_picture_and_a_right_screen_are_left_alone(make):
    rig = make()
    rig.shape = WIDE.size
    rig.api.windows[0].surface = SIZE
    rig.session.start()
    assert rig.launched_on == [] and rig.screens.calls == [] and rig.wake.calls == []
    rig = make(screens=FakeScreens(screen(WIDE)), running=False)
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}] and rig.screens.calls == []
    assert rig.guards == [] and rig.wake.calls == []


@pytest.mark.parametrize("running", [True, False])
def test_without_the_wish_a_16_9_game_is_played_as_it_is(make, running):
    rig = make(allowed=False, running=running)
    rig.session.start()
    rig.game.restart()
    assert rig.launched_on == [{A: FULL_HD.size}] * (1 if running else 2)
    assert rig.screens.calls == [] and rig.wake.calls == []
    assert rig.session.connect().screenshot().shape == (750, 1200, 3)


def test_a_game_that_was_started_wide_gets_its_shape_on_a_16_10_screen(make):
    rig = make(screens=FakeScreens(screen(WIDE)))
    rig.shape = FULL_HD.size  # started before the screen was changed by hand
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}] and rig.api.count("close") == 1
    assert rig.screens.calls == [] and rig.session.connect().size == SIZE


@pytest.mark.parametrize(
    ("mode", "offered", "alone"),
    [
        (FULL_HD, [FULL_HD, WIDE], False),
        (FULL_HD, [FULL_HD, SMALL], False),
        (FULL_HD, [FULL_HD], True),
        (WIDE, [WIDE], False),
        (Mode(1920, 1280, 60, 32), [Mode(1920, 1280, 60, 32)], False),
    ],
)
def test_a_16_9_screen_without_a_16_10_mode_is_played_on(make, mode, offered, alone):
    rig = make(screens=FakeScreens(screen(mode), modes=offered))
    assert rig.game._shape[0].only_wide() is alone and rig.screens.calls == []


def test_only_a_run_plays_on_a_16_9_screen_that_has_no_other_mode(window_config, monkeypatch):
    screens = FakeScreens(modes=[FULL_HD])
    monkeypatch.setattr(window_game, "Win32Screens", lambda: screens)
    monkeypatch.setattr(window_game, "Win32Place", FakeWake)

    def shape(**more):
        api = FakeWindowApi([FakeWindow()])
        build = window_game.build_window_session
        return build(window_config, None, api, fix_screen=True, **more).game._shape

    assert shape() is None and shape(must_be_right=True) is not None
    screens.offered[A].append(WIDE)
    assert shape() is not None


def test_the_next_mode_when_windows_refuses_the_first(make):
    rig = make()
    rig.screens.refused = {WIDE.size}
    rig.session.start()
    assert rig.launched_on == [{A: Size(1280, 800)}] and rig.as_before()


# -- several screens --------------------------------------------------------------------------


def test_the_screen_of_the_game_is_changed_as_well(make):
    screens = FakeScreens(screen(), screen(device=B, x=1920, main=False))
    screens.home = B
    rig = make(screens=screens)
    rig.asks = B
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size, B: WIDE.size}]
    assert rig.as_before() and screens.now[B].x == 1920


def test_a_game_that_opens_on_another_screen_is_tried_once_more(make):
    screens = FakeScreens(screen(), screen(device=B, x=1920, main=False))
    rig = make(screens=screens, running=False)
    rig.asks = B
    rig.at_launch = lambda: setattr(screens, "home", B)
    rig.session.start()
    assert rig.launched_on == [
        {A: WIDE.size, B: FULL_HD.size}, {A: WIDE.size, B: WIDE.size},
    ]  # fmt: skip
    assert rig.as_before()


def test_a_second_screen_that_is_not_used_is_no_obstacle(make):
    upright = Mode(1080, 1920, 60, 32, 1)
    screens = FakeScreens(screen(), screen(upright, B, 1920, False))
    screens.offered[B] = [upright]
    rig = make(screens=screens)
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size, B: upright.size}] and rig.as_before()


# -- what goes wrong --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "words"),
    [(FULL_HD, "1920x1080. has no 16:10 mode$"), (Mode(1080, 1920, 60, 32, 1), "upright")],
)
def test_without_a_mode_the_game_stays_open(make, mode, words):
    rig = make(screens=FakeScreens(screen(mode), modes=[mode]))
    with pytest.raises(NoScreenModeError, match=words):
        rig.session.start()
    assert rig.api.count("close") == 0 and rig.screens.calls == [] and rig.guards == []


def test_windows_refuses_every_mode(make):
    rig = make()
    rig.screens.refused = {WIDE.size, Size(1280, 800)}
    with pytest.raises(ScreenFixError, match="refused"):
        rig.session.start()
    # Not started right, but the game that was closed for it is open again.
    assert rig.launched_on == [{A: FULL_HD.size}] and rig.as_before()


def test_without_the_helper_nothing_is_changed(make):
    rig = make()

    def fails(*_args):
        raise ScreenFixError("no helper")

    rig.game._shape[0]._guard = fails
    with pytest.raises(ScreenFixError, match="no helper"):
        rig.session.start()
    assert rig.screens.calls == [] and rig.as_before() and rig.api.count("close") == 0


def test_a_locked_windows_is_left_alone(make):
    rig = make()
    rig.api.locked = True
    with pytest.raises(SessionLocked):
        rig.session.start()
    assert rig.api.count("close") == 0 and rig.screens.calls == []


def test_the_screen_is_back_when_the_launcher_fails(make):
    rig = make()
    rig.launch_code = 3
    with pytest.raises(GameError, match="code 3"):
        rig.session.start()
    assert rig.screens.calls[0][0] == "change" and rig.as_before()


def test_the_screen_is_back_when_no_window_comes(make):
    rig = make()
    rig.appears = False
    with pytest.raises(GameLaunchTimeout, match="did not appear"):
        rig.session.start()
    assert rig.as_before()


def test_the_screen_is_back_after_ctrl_c(make):
    rig = make()

    def ctrl_c():
        raise KeyboardInterrupt

    rig.at_launch = ctrl_c
    with pytest.raises(KeyboardInterrupt):
        rig.session.start()
    assert rig.screens.calls[0][0] == "change" and rig.as_before()


@pytest.mark.parametrize("launch_code", [0, 3])
def test_a_screen_that_does_not_go_back_is_said_and_left_to_the_helper(make, launch_code):
    rig = make()
    rig.screens.stuck, rig.launch_code = True, launch_code
    with pytest.raises(ScreenNotRestoredError, match="set back to 1920x1080") as info:
        rig.session.start()
    assert is_fatal(info.value) and read_note(rig.folder / FILE).before == rig.screens.settings
    assert [call[0] for call in rig.screens.calls[1:]] == ["reset", "put"] * 3


def test_a_start_that_does_not_help_is_not_repeated(make):
    rig = make()
    rig._picture = lambda client: Size(client.width, client.width * 9 // 16)
    rig.api.surface_for = rig._picture
    with pytest.raises(ScreenFixError, match="did not change it"):
        rig.session.start()
    assert len(rig.launched_on) == 1 and rig.as_before()


# -- the parts around it ----------------------------------------------------------------------


def test_the_steps_that_wake_the_window_can_be_exchanged(clock):
    wake = FakeWake()
    Waker(wake, clock.sleep, ["open", "show"]).wake(HWND, USER)
    assert wake.calls == ["open", "show"]
    with pytest.raises(KeyError):
        Waker(wake, clock.sleep, ["typo"])


def test_the_structures_have_the_size_windows_expects():
    sizes = [
        ctypes.sizeof(each)
        for each in (win32_place._DevMode, win32_place._DisplayDevice, win32_place._MonitorInfo)
    ]
    assert sizes == [220, 840, 104]
    raw = win32_place._raw(Mode(1680, 1050, 144, 32, 2))
    assert win32_place._mode(raw) == Mode(1680, 1050, 144, 32, 2)


def test_the_command_line_asks_for_it(tmp_path, default_data, monkeypatch, capsys, clock):
    default_data["bot"]["backend"] = "window"
    launcher = tmp_path / "Bootstrapper.exe"
    launcher.write_bytes(b"")
    default_data["window"]["launcher_path"] = str(launcher)
    config = parse_config(default_data, tmp_path)
    config = replace(config, logging=replace(config.logging, dir=tmp_path))
    monkeypatch.setattr(cli, "load_config", lambda _path: config)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    monkeypatch.setattr(cli, "setup_logging", lambda *_args, **_more: None)
    screens, wake = FakeScreens(), FakeWake()
    monkeypatch.setattr(window_game, "Win32Screens", lambda: screens)
    monkeypatch.setattr(window_game, "Win32Place", lambda: wake)
    guards = []
    make = ScreenFormat
    monkeypatch.setattr(
        window_game, "ScreenFormat",
        lambda *args, **more: make(*args, **more, guard=lambda path, *_: guards.append(path)),
    )  # fmt: skip
    api = FakeWindowApi([FakeWindow(visible=False)])
    api.appear_after(2)
    runner = FakeRunner()
    uri = window_game.LAUNCH_URI.format(package=config.game.package)
    runner.script([str(launcher), uri])
    more = {"runner": runner, "window_api": api, "sleep": clock.sleep, "clock": clock}
    assert cli.main(["start", "--fix-screen"], **more) == 0
    out = capsys.readouterr().out
    assert "flicker" in out and "ready" in out
    assert screens.calls == [("change", A, WIDE.size), ("reset",)]
    assert guards == [tmp_path / "user" / "cocbot" / FILE]  # one for all bot folders
    assert cli.build_parser().parse_args(["run", "--fix-screen"]).fix_screen
