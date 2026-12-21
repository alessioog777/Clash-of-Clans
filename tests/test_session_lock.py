"""Detection of a locked Windows session and the input it holds back (device, CLI, doctor)."""

import ctypes
import logging

import pytest
from fakes import FakeRunner, FakeWindow, FakeWindowApi
from test_cli_window import HWND, run, window_project  # noqa: F401 (fixture)

from cocbot import win32
from cocbot.config import parse_config
from cocbot.doctor import run_checks
from cocbot.errors import ConfigError, SessionLocked
from cocbot.geometry import Point
from cocbot.session_lock import (
    WTS_SESSIONSTATE_LOCK,
    WTS_SESSIONSTATE_UNLOCK,
    LockState,
    lock_state_from,
)
from cocbot.window import GameWindow, WindowDevice

LOCK, UNLOCK = WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK


# -- the decision ----------------------------------------------------------------------


@pytest.mark.parametrize("wts", [None, LOCK, UNLOCK])
@pytest.mark.parametrize("name", ["Default", "default", "DEFAULT"])
def test_the_user_desktop_is_unlocked_whatever_wts_says(name, wts):
    state = lock_state_from(True, name, wts)
    assert state == LockState(False, f"input desktop {name!r}")


@pytest.mark.parametrize("wts", [None, LOCK, UNLOCK])
@pytest.mark.parametrize("name", ["Winlogon", "Screen-saver", ""])
def test_another_input_desktop_is_locked_whatever_wts_says(name, wts):
    state = lock_state_from(True, name, wts)
    assert state.locked is True
    assert state.detail == f"input desktop is {name!r}, not 'Default'"


@pytest.mark.parametrize(
    ("wts", "locked", "session"),
    [(LOCK, True, "locked"), (UNLOCK, False, "unlocked"), (None, False, "state unknown")],
)
def test_an_unreadable_name_counts_as_locked_only_on_an_explicit_lock_flag(wts, locked, session):
    # The desktop could be opened, which a user process cannot do on the lock screen: an
    # unknown answer must not hold the bot.
    state = lock_state_from(True, None, wts)
    assert state == LockState(locked, f"input desktop name unreadable; session {session}")


@pytest.mark.parametrize(
    ("wts", "locked", "session"),
    [(LOCK, True, "locked"), (UNLOCK, False, "unlocked"), (None, True, "state unknown")],
)
def test_a_desktop_that_cannot_be_opened_is_locked_unless_wts_says_unlocked(wts, locked, session):
    state = lock_state_from(False, None, wts)
    assert state == LockState(locked, f"input desktop cannot be opened; session {session}")


@pytest.mark.parametrize("wts", [2, -1, 0xFFFFFFFF])
def test_other_wts_flags_are_unknown(wts):
    assert lock_state_from(True, None, wts).locked is False
    assert lock_state_from(False, None, wts).locked is True


# -- the Win32 queries, on fake libraries -----------------------------------------------


class FakeUser32:
    def __init__(self, handle: int = 0x44, name: str | None = "Default") -> None:
        self.handle = handle
        self.name = name
        self.opened: list[int] = []
        self.closed: list[int] = []

    def OpenInputDesktop(self, flags, inherit, access):  # noqa: N802 (Win32 name)
        self.opened.append(access)
        return self.handle

    def GetUserObjectInformationW(self, handle, index, buffer, size, needed):  # noqa: N802
        assert (handle, index) == (self.handle, 2)
        assert size == ctypes.sizeof(buffer)
        if self.name is None:
            return 0
        buffer.value = self.name
        return 1

    def CloseDesktop(self, handle):  # noqa: N802
        self.closed.append(handle)
        return 1


class FakeWtsApi:
    def __init__(self, flags: int | None = UNLOCK, *, level: int = 1, short: bool = False) -> None:
        self.flags = flags
        self.level = level
        self.short = short
        self.queries = 0
        self.freed: list[int] = []
        self._info = win32._WtsInfoEx()

    def WTSQuerySessionInformationW(self, server, session, info_class, buffer, returned):  # noqa: N802
        assert (server, session, info_class) == (None, 0xFFFFFFFF, 25)
        self.queries += 1
        if self.flags is None:
            return 0
        self._info.Level = self.level
        self._info.Data.SessionFlags = self.flags
        buffer._obj.value = ctypes.addressof(self._info)
        returned._obj.value = ctypes.sizeof(self._info) - (8 if self.short else 0)
        return 1

    def WTSFreeMemory(self, pointer):  # noqa: N802
        self.freed.append(pointer.value)


def api_with(user32, wts) -> win32.Win32Api:
    api = object.__new__(win32.Win32Api)
    api._user32 = user32
    api._wtsapi32 = wts
    return api


def test_the_wts_structure_puts_the_flags_where_windows_does():
    # WTSINFOEXW: a DWORD level, then the union aligned to 8 bytes by its LARGE_INTEGERs.
    assert win32._WtsInfoEx.Data.offset == 8
    assert win32._WtsInfoExLevel1.SessionFlags.offset == 8
    assert win32._WtsInfoExLevel1.LogonTime.offset == 160


def test_an_open_user_desktop_answers_without_asking_wts():
    user32, wts = FakeUser32(), FakeWtsApi(LOCK)
    state = api_with(user32, wts).lock_state()
    assert state == LockState(False, "input desktop 'Default'")
    assert user32.opened == [0x0001 | 0x0100]
    assert user32.closed == [0x44]
    assert wts.queries == 0


def test_the_lock_screen_desktop_is_locked():
    user32 = FakeUser32(name="Winlogon")
    assert api_with(user32, FakeWtsApi(UNLOCK)).lock_state().locked is True
    assert user32.closed == [0x44]


@pytest.mark.parametrize(("flags", "locked"), [(LOCK, True), (UNLOCK, False), (None, True)])
def test_a_desktop_that_cannot_be_opened_asks_wts(flags, locked):
    wts = FakeWtsApi(flags)
    user32 = FakeUser32(handle=0)
    assert api_with(user32, wts).lock_state().locked is locked
    assert wts.queries == 1
    assert user32.closed == []
    assert wts.freed == ([] if flags is None else [ctypes.addressof(wts._info)])


@pytest.mark.parametrize(("flags", "locked"), [(LOCK, True), (UNLOCK, False), (None, False)])
def test_an_unreadable_desktop_name_asks_wts(flags, locked):
    user32 = FakeUser32(name=None)
    assert api_with(user32, FakeWtsApi(flags)).lock_state().locked is locked
    assert user32.closed == [0x44]


@pytest.mark.parametrize("wts", [FakeWtsApi(LOCK, level=2), FakeWtsApi(LOCK, short=True)])
def test_a_wts_answer_of_another_shape_is_unknown(wts):
    state = api_with(FakeUser32(handle=0), wts).lock_state()
    assert state == LockState(True, "input desktop cannot be opened; session state unknown")
    assert wts.freed == [ctypes.addressof(wts._info)]


def test_without_wtsapi32_only_the_desktop_decides():
    assert api_with(FakeUser32(), None).lock_state().locked is False
    assert api_with(FakeUser32(handle=0), None).lock_state().locked is True


def test_a_failing_call_counts_as_no_answer():
    class Raising(FakeUser32):
        def OpenInputDesktop(self, flags, inherit, access):  # noqa: N802
            raise OSError("access violation")

    assert api_with(Raising(), FakeWtsApi(UNLOCK)).lock_state().locked is False
    assert api_with(Raising(), FakeWtsApi(LOCK)).lock_state().locked is True


@pytest.mark.skipif(not hasattr(ctypes, "WinDLL"), reason="needs the Win32 API")
def test_the_real_session_of_the_test_run_is_answered():
    # Whatever the answer, the real calls work and give one; tests run unlocked usually.
    state = win32.Win32Api().lock_state()
    assert isinstance(state.locked, bool)
    assert state.detail


# -- the device ----------------------------------------------------------------------------


@pytest.fixture
def locked_device(window_config):
    api = FakeWindowApi([FakeWindow()])
    api.locked = True
    window = GameWindow(api, window_config.window, sleep=lambda _: None)
    device = WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=lambda _: None)
    return api, device


@pytest.mark.parametrize(
    "gesture",
    [
        lambda device: device.tap(Point(10, 10)),
        lambda device: device.swipe(Point(10, 10), Point(100, 100), 100),
        lambda device: device.wheel(Point(600, 375), -3),
    ],
    ids=["tap", "swipe", "wheel"],
)
def test_a_locked_session_refuses_every_gesture_before_any_message(locked_device, gesture):
    api, device = locked_device
    with pytest.raises(SessionLocked, match="session is locked") as info:
        gesture(device)
    assert info.value.exit_code == 6
    assert api.posted() == []
    # Not even the window was looked up or resized for it.
    assert api.calls == []
    assert api.lock_checks == 1


def test_screenshots_still_work_while_locked(locked_device):
    api, device = locked_device
    assert device.screenshot().shape == (750, 1200, 3)
    assert api.lock_checks == 0


def test_input_flows_again_after_the_unlock(locked_device):
    api, device = locked_device
    with pytest.raises(SessionLocked):
        device.tap(Point(5, 5))
    api.locked = False
    device.tap(Point(5, 5))
    assert [call[0] for call in api.posted()] == ["mouse_move", "mouse_down", "mouse_up"]


def test_an_invalid_gesture_is_refused_before_the_lock_is_asked(locked_device):
    api, device = locked_device
    with pytest.raises(Exception, match="outside"):
        device.tap(Point(5000, 5))
    assert api.lock_checks == 0


# -- command line ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv", [["tap", "10", "10"], ["swipe", "600", "400", "700", "340"]], ids=["tap", "swipe"]
)
def test_cli_input_fails_with_a_clear_message_while_locked(window_project, argv, capsys):  # noqa: F811
    api = FakeWindowApi([FakeWindow()])
    api.locked = True
    assert run(argv, FakeRunner(), api) == 6
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: the Windows session is locked")
    assert "unlock the session" in captured.err
    assert api.posted() == []


def test_cocbot_run_pauses_while_locked(window_project, caplog):  # noqa: F811
    api = FakeWindowApi([FakeWindow()])
    api.locked = True
    slept: list[float] = []
    with caplog.at_level(logging.INFO, logger="cocbot"):
        assert run(["run", "--max-ticks", "3"], FakeRunner(), api, sleep=slept.append) == 0
    assert api.posted() == []
    assert api.count("capture_client") == 0
    assert slept == [10.0] * 3
    locked = [r for r in caplog.records if r.getMessage().startswith("event=session_locked")]
    assert len(locked) == 1 and locked[0].levelno == logging.WARNING


# -- doctor and config ---------------------------------------------------------------------


@pytest.mark.parametrize(("locked", "status"), [(False, "ok"), (True, "fail")])
def test_doctor_reports_the_session(window_config, locked, status):
    api = FakeWindowApi([FakeWindow()])
    api.locked = locked
    row = run_checks(window_config, FakeRunner(), window_api=api)[-1]
    assert (row.name, row.status) == ("session", status)
    if locked:
        assert row.detail == "locked: input desktop is 'Winlogon', not 'Default'"
        assert row.hint.startswith("unlock the Windows session")
    else:
        assert row.detail == "unlocked: input desktop 'Default'"


def test_doctor_checks_the_session_also_without_a_game_window(window_config):
    api = FakeWindowApi([])
    api.locked = True
    assert run_checks(window_config, FakeRunner(), window_api=api)[-1].status == "fail"


def test_lock_poll_is_configured(default_data, tmp_path):
    assert parse_config(default_data, tmp_path).supervisor.lock_poll_s == 10
    for bad in (0, 601, float("nan"), "10"):
        default_data["supervisor"]["lock_poll_s"] = bad
        with pytest.raises(ConfigError, match="supervisor.lock_poll_s"):
            parse_config(default_data, tmp_path)
