from dataclasses import replace
from pathlib import Path

import pytest

from cocbot.adb import Adb
from cocbot.errors import (
    AdbError,
    CommandFailed,
    DeviceNotFound,
    GameError,
    GameLaunchTimeout,
    GameNotInstalled,
)
from cocbot.game import (
    LAUNCH_ARGS,
    STOP_POLL_S,
    AdbGame,
    parse_focused_task,
    parse_foreground_package,
    task_contains_package,
)

EXE = str(Path("C:/fake/adb.exe"))
SERIAL = "127.0.0.1:5557"
PACKAGE = "com.android.settings"
SHELL = (EXE, "-s", SERIAL, "shell")
DUMPSYS = (*SHELL, "dumpsys", "window")
ACTIVITIES = (*SHELL, "dumpsys", "activity", "activities")
PIDOF = (*SHELL, "pidof", PACKAGE)
FORCE_STOP = (*SHELL, "am", "force-stop", PACKAGE)
AM_START = (
    *SHELL,
    "am",
    "start",
    "-a",
    "android.intent.action.MAIN",
    "-c",
    "android.intent.category.LAUNCHER",
    PACKAGE,
)

# Lines observed on the live instance (Android 14 image of LDPlayer 9).
LAUNCHER_FOCUS = (
    "  mCurrentFocus=Window{bc1ea4e u0 com.ldmnq.launcher3/com.android.launcher3.Launcher}\n"
)
LAUNCHER_APP = (
    "  mFocusedApp=ActivityRecord{c774634 u0 com.ldmnq.launcher3/com.android.launcher3.Launcher"
    " t6}\n"
)
SETTINGS_FOCUS = (
    "  mCurrentFocus=Window{9f4d5f2 u0 com.android.settings/com.android.settings.Settings}\n"
)
SETTINGS_APP = "  mFocusedApp=ActivityRecord{7fc0bce u0 com.android.settings/.Settings t8}\n"
LAUNCHER = "WINDOW MANAGER DISPLAY CONTENTS\n" + LAUNCHER_FOCUS + LAUNCHER_APP + "  other=1\n"
SETTINGS = "WINDOW MANAGER DISPLAY CONTENTS\n" + SETTINGS_FOCUS + SETTINGS_APP + "  other=1\n"
AFTER_FORCE_STOP = LAUNCHER_FOCUS + "  mFocusedApp=null\n"
STARTING = (
    b"Starting: Intent { act=android.intent.action.MAIN "
    b"cat=[android.intent.category.LAUNCHER] pkg=com.android.settings }\r\n"
)
WARNING_TOP = (
    b"Warning: Activity not started, intent has been delivered to currently running "
    b"top-most instance.\r\n"
)
WARNING_FRONT = b"Warning: Activity not started, its current task has been brought to the front\r\n"
ERROR_UNRESOLVED = (
    b"Error: Activity not started, unable to resolve Intent { act=android.intent.action.MAIN "
    b"cat=[android.intent.category.LAUNCHER] flg=0x10000000 pkg=com.android.settings }\r\n"
)

# 'dumpsys activity activities' and 'dumpsys window' with a Google sign-in activity on top
# of another app's task, as observed on the live instance (the task owner stands in for
# the game here).
VENDING = "com.android.vending"
SIGN_IN_APP = (
    "  mFocusedApp=ActivityRecord{2b89332 u0 com.google.android.gms/"
    ".auth.uiflows.minutemaid.MinuteMaidActivity t11}\n"
)
SIGN_IN = "  mCurrentFocus=null\n" + SIGN_IN_APP
ACTIVITIES_HEAD = (
    "ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)\n"
    "Display #0 (activities from top to bottom):\n"
)
ACTIVITIES_HOME = (
    "  * Task{6849c95 #1 type=home U=0 visible=false sz=1}\n"
    "    * Task{7cfbe8 #6 type=home I=com.ldmnq.launcher3/com.android.launcher3.Launcher}\n"
    "      * Hist  #0: ActivityRecord{c774634 u0 com.ldmnq.launcher3/"
    "com.android.launcher3.Launcher t6}\n"
)
ACTIVITIES_SIGN_IN = (
    ACTIVITIES_HEAD
    + "  * Task{43ffa12 #11 type=standard A=10041:com.android.vending U=0 visible=true sz=2}\n"
    "    * Hist  #1: ActivityRecord{2b89332 u0 com.google.android.gms/"
    ".auth.uiflows.minutemaid.MinuteMaidActivity t11}\n"
    "      packageName=com.google.android.gms processName=com.google.android.gms.ui\n"
    "    * Hist  #0: ActivityRecord{9a1c3d0 u0 com.android.vending/"
    "com.google.android.finsky.activities.UnauthenticatedMainActivity t11}\n"
    + ACTIVITIES_HOME
    + "  ResumedActivity: ActivityRecord{2b89332 u0 com.google.android.gms/"
    ".auth.uiflows.minutemaid.MinuteMaidActivity t11}\n"
)
ACTIVITIES_LAUNCHER = ACTIVITIES_HEAD + ACTIVITIES_HOME


def crlf(text: str) -> bytes:
    return text.replace("\n", "\r\n").encode()


@pytest.fixture
def game(config, runner, clock):
    adb = Adb(Path(EXE), runner, 15, SERIAL)
    cfg = replace(config.game, package=PACKAGE, launch_timeout_s=10, stop_timeout_s=2)
    return AdbGame(adb, cfg, poll_interval_s=2, sleep=clock.sleep, clock=clock)


def test_launch_args_name_no_activity():
    assert LAUNCH_ARGS == AM_START[4:-1]
    assert not any("/" in item for item in LAUNCH_ARGS)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (LAUNCHER, "com.ldmnq.launcher3"),
        (SETTINGS, "com.android.settings"),
        (AFTER_FORCE_STOP, "com.ldmnq.launcher3"),
        (SETTINGS.replace("\n", "\r\n"), "com.android.settings"),
        # The focused app wins over the focused window (e.g. a dialog of another package).
        (LAUNCHER_FOCUS + SETTINGS_APP, "com.android.settings"),
        ("  mCurrentFocus=null\n  mFocusedApp=null\n", None),
        ("  mCurrentFocus=Window{1a2b3c u0 Application Not Responding}\n", None),
        ("  mFocusedApp=null\n", None),
    ],
)
def test_parse_foreground_package(text, expected):
    assert parse_foreground_package(text) == expected


@pytest.mark.parametrize("text", ["", "WINDOW MANAGER DISPLAY CONTENTS\n", "error: closed"])
def test_parse_foreground_package_without_any_focus_entry_is_an_error(text):
    with pytest.raises(AdbError, match="dumpsys window"):
        parse_foreground_package(text)


def test_is_foreground_reads_dumpsys_window(game, runner):
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    runner.script(DUMPSYS, stdout=crlf(LAUNCHER))
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_LAUNCHER))
    assert game.is_foreground() is True
    assert game.is_foreground() is False
    assert runner.calls == [DUMPSYS, DUMPSYS, ACTIVITIES]


def test_foreground_package(game, runner):
    runner.script(DUMPSYS, stdout=crlf(AFTER_FORCE_STOP))
    assert game.foreground_package() == "com.ldmnq.launcher3"


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        (b"package:com.android.settings\r\npackage:com.android.settings.intelligence\r\n", True),
        (b"package:com.android.settings.intelligence\r\n", False),
        (b"", False),
    ],
)
def test_is_installed_needs_the_exact_line(game, runner, stdout, expected):
    argv = (*SHELL, "pm", "list", "packages", PACKAGE)
    runner.script(argv, stdout=stdout)
    assert game.is_installed() is expected
    assert runner.calls == [argv]


def test_is_running(game, runner):
    runner.script(PIDOF, stdout=b"3527\r\n")
    runner.script(PIDOF, returncode=1)
    runner.script(PIDOF, stdout=b"3527 3601\r\n")
    runner.script(PIDOF, stdout=b"\r\n")
    assert [game.is_running() for _ in range(4)] == [True, False, True, False]


def test_is_running_re_raises_real_failures(game, runner):
    runner.script(PIDOF, stderr=b"/system/bin/sh: pidof: not found", returncode=1)
    with pytest.raises(CommandFailed):
        game.is_running()
    runner.script(PIDOF, returncode=127)
    with pytest.raises(CommandFailed):
        game.is_running()
    runner.script(PIDOF, stderr=b"adb.exe: device '127.0.0.1:5557' not found", returncode=1)
    with pytest.raises(DeviceNotFound):
        game.is_running()


def test_launch_issues_the_package_restricted_intent(game, runner, clock):
    runner.script(AM_START, stdout=STARTING)
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    game.launch()
    assert runner.calls == [AM_START, DUMPSYS]
    assert clock.sleeps == []


@pytest.mark.parametrize("warning", [WARNING_TOP, WARNING_FRONT])
def test_launch_treats_warnings_as_success(game, runner, warning):
    runner.script(AM_START, stdout=STARTING, stderr=warning)
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    game.launch()


@pytest.mark.parametrize("stream", ["stderr", "stdout"])
def test_launch_of_a_missing_package_does_not_poll(game, runner, clock, stream):
    # 'am start' reports on stderr; adb without the shell protocol merges that into stdout.
    output = {"stdout": STARTING, "stderr": b""}
    output[stream] += ERROR_UNRESOLVED
    runner.script(AM_START, **output)
    with pytest.raises(GameNotInstalled, match="com.android.settings is not installed") as info:
        game.launch()
    assert "install the game by hand" in str(info.value)
    assert runner.calls == [AM_START]
    assert clock.sleeps == []


@pytest.mark.parametrize("stream", ["stderr", "stdout"])
def test_launch_with_another_error_is_a_game_error(game, runner, stream):
    runner.script(AM_START, **{stream: b"Error: Activity class does not exist.\r\n"})
    with pytest.raises(GameError, match="Activity class does not exist") as info:
        game.launch()
    assert not isinstance(info.value, GameNotInstalled)
    assert runner.calls == [AM_START]


def test_launch_polls_until_the_game_is_in_front(game, runner, clock):
    runner.script(AM_START, stdout=STARTING)
    runner.script(DUMPSYS, stdout=crlf(LAUNCHER))
    runner.script(DUMPSYS, stdout=crlf(AFTER_FORCE_STOP))
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_LAUNCHER))
    game.launch()
    assert runner.count(*DUMPSYS) == 3
    assert clock.sleeps == [2, 2]


def test_launch_times_out_at_the_deadline(game, runner, clock):
    runner.script(AM_START, stdout=STARTING)
    runner.script(DUMPSYS, stdout=crlf(LAUNCHER), repeat=True)
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_LAUNCHER), repeat=True)
    with pytest.raises(GameLaunchTimeout) as info:
        game.launch()
    assert "within 10 s" in str(info.value)
    assert "foreground: com.ldmnq.launcher3" in str(info.value)
    assert info.value.transient is True
    assert info.value.exit_code == 3
    assert clock.now == 10
    assert runner.count(*DUMPSYS) == 6


def test_launch_timeout_names_no_foreground_app(game, runner):
    runner.script(AM_START, stdout=STARTING)
    runner.script(DUMPSYS, stdout=b"  mCurrentFocus=null\r\n  mFocusedApp=null\r\n", repeat=True)
    with pytest.raises(GameLaunchTimeout, match=r"foreground: none"):
        game.launch()


def test_force_stop_polls_until_the_process_is_gone(game, runner, clock):
    runner.script(FORCE_STOP)
    runner.script(PIDOF, stdout=b"3527\r\n")
    runner.script(PIDOF, returncode=1)
    game.force_stop()
    assert runner.calls == [FORCE_STOP, PIDOF, PIDOF]
    assert clock.sleeps == [STOP_POLL_S]


def test_force_stop_fails_when_the_process_survives(game, runner, clock):
    runner.script(FORCE_STOP)
    runner.script(PIDOF, stdout=b"3527\r\n", repeat=True)
    with pytest.raises(GameError, match="still running 2 s after a force-stop"):
        game.force_stop()
    assert clock.now == 2


def test_restart_stops_then_launches(game, runner):
    runner.script(FORCE_STOP)
    runner.script(PIDOF, returncode=1)
    runner.script(AM_START, stdout=STARTING)
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    game.restart()
    assert runner.calls == [FORCE_STOP, PIDOF, AM_START, DUMPSYS]


def test_restart_does_not_launch_when_the_stop_failed(game, runner):
    runner.script(FORCE_STOP)
    runner.script(PIDOF, stdout=b"3527\r\n", repeat=True)
    with pytest.raises(GameError):
        game.restart()
    assert runner.count(*AM_START) == 0


def test_constructor_validates_its_input(config, runner):
    bound = Adb(Path(EXE), runner, 15, SERIAL)
    with pytest.raises(ValueError, match="serial"):
        AdbGame(Adb(Path(EXE), runner, 15), config.game, poll_interval_s=2)
    for package in ("com.example; reboot", "", "com.example/.Main", "com example"):
        with pytest.raises(ValueError, match="package"):
            AdbGame(bound, replace(config.game, package=package), poll_interval_s=2)
    with pytest.raises(ValueError, match="poll_interval_s"):
        AdbGame(bound, config.game, poll_interval_s=0)
    assert AdbGame(bound, config.game, poll_interval_s=2).package == "com.supercell.clashofclans"
    assert runner.calls == []


@pytest.fixture
def vending(config, runner, clock):
    adb = Adb(Path(EXE), runner, 15, SERIAL)
    cfg = replace(config.game, package=VENDING, launch_timeout_s=10, stop_timeout_s=2)
    return AdbGame(adb, cfg, poll_interval_s=2, sleep=clock.sleep, clock=clock)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (LAUNCHER, 6),
        (SETTINGS, 8),
        (SIGN_IN, 11),
        (AFTER_FORCE_STOP, None),
        ("  mCurrentFocus=null\n  mFocusedApp=null\n", None),
        ("  mFocusedApp=ActivityRecord{7fc0bce u0 com.android.settings/.Settings t8 f}}\n", 8),
    ],
)
def test_parse_focused_task(text, expected):
    assert parse_focused_task(text) == expected


@pytest.mark.parametrize(
    ("task_id", "package", "expected"),
    [
        (11, VENDING, True),
        (11, "com.google.android.gms", True),
        (6, VENDING, False),
        (11, "com.ldmnq.launcher3", False),
        (6, "com.ldmnq.launcher3", True),
        (1, VENDING, False),
        (11, "com.android", False),
    ],
)
def test_task_contains_package(task_id, package, expected):
    assert task_contains_package(ACTIVITIES_SIGN_IN, task_id, package) is expected
    assert task_contains_package("", task_id, package) is False


def test_a_foreign_activity_on_top_of_the_game_task_is_still_foreground(vending, runner):
    runner.script(DUMPSYS, stdout=crlf(SIGN_IN), repeat=True)
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_SIGN_IN))
    assert vending.is_foreground() is True
    assert vending.foreground_package() == "com.google.android.gms"
    assert runner.count(*ACTIVITIES) == 1


def test_a_foreign_activity_on_a_foreign_task_is_not_foreground(game, runner):
    # The same sign-in screen, but the game (Settings here) does not own task 11.
    runner.script(DUMPSYS, stdout=crlf(SIGN_IN))
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_SIGN_IN))
    assert game.is_foreground() is False
    assert runner.calls == [DUMPSYS, ACTIVITIES]


def test_the_task_is_looked_up_only_when_another_package_is_focused(game, runner):
    runner.script(DUMPSYS, stdout=crlf(SETTINGS))
    runner.script(DUMPSYS, stdout=crlf(AFTER_FORCE_STOP))
    assert game.is_foreground() is True
    # Nothing but the launcher window is focused: there is no task to look up.
    assert game.is_foreground() is False
    assert runner.calls == [DUMPSYS, DUMPSYS]


def test_launch_accepts_a_foreign_activity_on_top_of_the_game_task(vending, runner, clock):
    start = (*AM_START[:-1], VENDING)
    runner.script(start, stdout=STARTING)
    runner.script(DUMPSYS, stdout=crlf(SIGN_IN))
    runner.script(ACTIVITIES, stdout=crlf(ACTIVITIES_SIGN_IN))
    vending.launch()
    assert runner.calls == [start, DUMPSYS, ACTIVITIES]
    assert clock.sleeps == []
