"""When the screen must not be changed, and restarts by the watchdog with a changed screen."""

import logging
import os
from dataclasses import replace
from datetime import datetime

import pytest
from fakes import FakeWindow
from test_window_format import FULL_HD, HWND, USER, WIDE, A, Rig, screen

from cocbot import app_events, cli, panel_text, screen_wait
from cocbot.app_text import problem
from cocbot.config import parse_config
from cocbot.errors import (
    NoScreenModeError,
    ScreenBusyError,
    ScreenChangesError,
    ScreenFixError,
    SessionLocked,
    ToolNotFoundError,
    WatchdogGaveUp,
)
from cocbot.events import is_fatal
from cocbot.geometry import Size
from cocbot.panel_log import LogEvent
from cocbot.panel_run import RunStatus, RunView
from cocbot.screen_modes import FILE, Mode, Note, read_note, write_note
from cocbot.screen_wait import LIMIT_S, RETRY_S
from cocbot.supervisor import Supervisor, default_registry
from cocbot.vision import ScreenClassifier
from cocbot.window_format import MAX_CHANGES, Waker

PLAYED = screen(Mode(1280, 720, 60, 32))  # what the user's own game has set


@pytest.fixture
def make(window_config, clock):
    return lambda **more: Rig(window_config, clock, **more)


def right(rig) -> None:
    """The game runs in the right shape."""
    rig.session.start()
    rig.launched_on.clear()
    rig.screens.calls.clear()
    rig.api.calls.clear()


def user_plays(rig, plays=True) -> None:
    rig.screens.now = {A: PLAYED if plays else screen()}


# -- a full-screen program ---------------------------------------------------------------------


@pytest.mark.parametrize("act", ["restart", "stop"])
def test_the_size_of_a_full_screen_program_is_never_changed_or_kept(make, act):
    rig = make()
    right(rig)
    user_plays(rig)
    with pytest.raises(ScreenBusyError, match="1280x720 instead of 1920x1080, probably") as info:
        rig.game.restart() if act == "restart" else rig.session.stop()
    assert not is_fatal(info.value) and rig.screens.calls == [] and rig.launched_on == []
    assert rig.api.count("close") == 0 and rig.screens.shown() == (PLAYED,)
    assert not (rig.folder / FILE).exists()


def test_a_full_screen_program_that_starts_while_the_helper_does(make):
    rig = make()
    right(rig)
    rig.game._shape[0]._guard = lambda *_args: user_plays(rig)
    with pytest.raises(ScreenBusyError):
        rig.game.restart()
    assert rig.screens.calls == [] and rig.api.count("close") == 0
    assert rig.screens.shown() == (PLAYED,) and not (rig.folder / FILE).exists()


def test_a_full_screen_program_that_starts_during_the_change_keeps_its_size(make):
    rig = make()
    rig.at_launch = lambda: user_plays(rig)
    rig._picture = rig.api.surface_for = lambda client: client
    rig.game.restart()
    assert rig.screens.calls == [("change", A, WIDE.size)] and rig.screens.shown() == (PLAYED,)


def test_a_size_with_another_rate_is_still_the_stored_one(make):
    rig = make()
    rig.screens.settings = (screen(replace(FULL_HD, rate=144)),)
    rig.session.start()
    assert rig.launched_on == [{A: WIDE.size}] and rig.as_before()


def loop(rig, config, clock, **more) -> Supervisor:
    watchdog = replace(config.watchdog, frozen_s=10, not_foreground_s=10, device_lost_s=10)
    return Supervisor(
        replace(config, watchdog=watchdog), rig.session, ScreenClassifier([]), default_registry(),
        game_factory=lambda _device: rig.game, **{"sleep": clock.sleep, "clock": clock, **more},
    )  # fmt: skip


def turn(bot, clock, seconds) -> None:
    until = clock() + seconds
    while clock() < until:
        bot.tick()
        clock.sleep(10)


@pytest.mark.parametrize("game_is_open", [True, False])
def test_the_watchdog_waits_for_the_full_screen_program(make, window_config, clock, game_is_open):
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.launched_on.clear()
    rig.screens.calls.clear()
    rig.api.calls.clear()
    frame = rig.api.capture_client(HWND)
    rig.api.frames = [frame]  # the game hangs
    rig.api.windows[0].visible = game_is_open
    user_plays(rig)
    turn(bot, clock, 1200)
    assert rig.api.count("close") == 0 and rig.launched_on == [] and rig.screens.calls == []
    assert bot.watchdog.game_restarts == bot.watchdog.emulator_restarts == 0
    user_plays(rig, False)  # the user has ended it
    rig.at_launch = rig.api.frames.clear  # and a new start cures the game
    turn(bot, clock, RETRY_S + 60)
    assert rig.launched_on[0] == {A: WIDE.size} and rig.as_before()
    assert rig.game.is_running()


def test_the_wait_has_an_end_with_the_reason(
    make, window_config, clock, supervisor_logs, monkeypatch
):
    assert LIMIT_S == 10800
    monkeypatch.setattr(screen_wait, "LIMIT_S", 1800)
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.api.calls.clear()
    rig.api.frames = [rig.api.capture_client(HWND)]
    user_plays(rig)
    began = clock()
    with pytest.raises(ScreenBusyError, match="full-screen"):
        turn(bot, clock, 3600)
    assert 1800 <= clock() - began < 2400 and rig.api.count("close") == 0
    tries = [r for r in supervisor_logs.messages if r.startswith("event=restart_postponed")]
    assert 7 <= len(tries) <= 1800 / RETRY_S + 1


def test_a_lock_that_comes_with_a_restart_does_not_count(make, window_config, clock):
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.api.calls.clear()
    rig.api.frames = [rig.api.capture_client(HWND)]
    rig.api.locked = True
    with pytest.raises(SessionLocked):
        rig.game.restart()
    turn(bot, clock, 60)  # this loop does not ask for the lock itself
    assert rig.api.count("close") == 0 and bot.watchdog.game_restarts == 0


def test_the_window_says_what_it_waits_for():
    event = LogEvent(datetime(2026, 12, 25), "WARNING", "restart_postponed", {})
    waits = app_events.activity(event)
    view = RunView(RunStatus.RUNNING)
    assert problem(view, waits, event.at).title == "The bot cannot change your screen right now"
    assert app_events.news(event).kind == "warn"
    assert panel_text._ACTIVITIES["restart_postponed"] == panel_text.SCREEN_BUSY


# -- the game does not stay closed -------------------------------------------------------------


def test_without_the_launcher_nothing_is_done_at_all(make):
    rig = make()
    right(rig)
    rig.guards.clear()
    rig.game._launcher_path.unlink()
    for act in (rig.game.restart, rig.session.stop):
        with pytest.raises(ToolNotFoundError):
            act()
    assert rig.api.count("close") == 0 and rig.screens.calls == [] and rig.guards == []


def test_the_helper_watches_before_the_game_is_closed(make):
    rig = make()
    right(rig)
    real, closed = rig.game._shape[0]._guard, []

    def guard(*args):
        closed.append(rig.api.count("close"))
        real(*args)

    rig.game._shape[0]._guard = guard
    rig.game.restart()
    assert closed == [0] and rig.api.count("close") == 1


def test_a_game_that_was_closed_for_a_session_restart_is_opened_again(make):
    rig = make()
    right(rig)
    rig.session.stop()

    def fails(*_args):
        raise ScreenFixError("no helper")

    rig.game._shape[0]._guard = fails
    with pytest.raises(ScreenFixError, match="no helper"):
        rig.session.start()
    assert rig.launched_on == [{A: FULL_HD.size}] and rig.game.is_running()


# -- no endless flicker ------------------------------------------------------------------------


def test_a_failed_fix_ends_the_run(make, window_config, clock):
    for error in (ScreenFixError("x"), NoScreenModeError("x"), ScreenChangesError("x")):
        assert is_fatal(error)
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.launched_on.clear()
    rig.api.frames = [rig.api.capture_client(HWND)]
    rig._picture = rig.api.surface_for = lambda client: Size(client.width, client.width * 9 // 16)
    with pytest.raises(ScreenFixError, match="did not change it"):
        turn(bot, clock, 3600)
    assert len(rig.launched_on) == 1 and rig.as_before()


def test_the_screen_is_not_changed_again_and_again(make, clock):
    rig = make()
    for _ in range(MAX_CHANGES):
        rig.game.restart()
    rig.api.calls.clear()
    with pytest.raises(ScreenChangesError, match="6 times within an hour"):
        rig.game.restart()
    assert len(rig.launched_on) == MAX_CHANGES and rig.api.count("close") == 0
    clock.sleep(3600)
    rig.game.restart()
    assert len(rig.launched_on) == MAX_CHANGES + 1


def test_a_picture_that_gets_its_shape_a_moment_later_is_fine(make, clock):
    rig = make()
    right(rig)
    started = []
    rig.at_launch = lambda: started.append(clock())

    def picture(client):
        late = started and clock() - started[0] < 12
        return Size(client.width, client.width * 9 // 16) if late else client

    rig.api.surface_for = rig._picture = picture
    real = rig.api.surface_size
    rig.api.surface_size = lambda hwnd: (
        None if real(hwnd) is None else picture(rig.api.client_size(hwnd))
    )
    rig.game.restart()
    assert len(started) == 1 and clock() - started[0] >= 12


# -- the steps for the taps --------------------------------------------------------------------


@pytest.fixture
def lines(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return lambda: [m for m in caplog.messages if m.startswith("event=")]


def test_the_log_shows_the_whole_start(make, lines):
    make().session.start()
    names = [line.split()[0].removeprefix("event=") for line in lines()]
    assert names == [
        "screen_changed", "game_window_there", "screen_back", *["window_wake_step"] * 4,
        "window_woken",
    ]  # fmt: skip
    steps = [line.partition(" ")[2] for line in lines()[3:7]]
    assert steps == [
        "step=minimize focus=former", "step=open focus=game", "step=minimize focus=former",
        "step=show focus=former",
    ]  # fmt: skip
    assert "steps=minimize,open,minimize,show got_focus=True focus_back=True" in lines()[-1]
    assert "size=1920x1080 changed_s=" in lines()[2]


def test_the_log_shows_a_focus_that_was_refused_or_not_given_back(make, clock, lines):
    rig = make()
    rig.wake.open_active = lambda _hwnd: None
    Waker(rig.wake, clock.sleep).wake(HWND, USER)
    assert "got_focus=False focus_back=True" in lines()[-1]
    Waker(rig.wake, clock.sleep, ["show"]).wake(HWND, 99)
    assert "focus=other" in lines()[-2] and "focus_back=False" in lines()[-1]
    Waker(rig.wake, clock.sleep, []).wake(HWND, USER)
    assert "steps=none" in lines()[-1]


def test_the_window_that_is_there_in_the_end_is_woken(make):
    rig = make(running=False)
    first = rig.api.windows[0]
    newer = FakeWindow(hwnd=0x999, surface=Size(1200, 750), visible=False)
    rig.api.windows.append(newer)
    real, woken = rig.game._wait_usable, []

    def wait(deadline):  # Google Play Games makes a new window meanwhile
        first.visible, newer.visible = False, True
        return real(deadline)

    rig.game._wait_usable = wait
    rig.game._shape[1]._steps = [("show", woken.append)]
    rig.session.start()
    assert woken == [0x999]


# -- two bots, dry runs, the emulator ----------------------------------------------------------


def test_a_second_bot_waits_while_the_first_one_changes_the_screen(make):
    rig = make()
    right(rig)
    note = Note(os.getppid(), 1e12, rig.screens.shown(), {A: ((1680, 1050),)})
    write_note(rig.folder / FILE, note)
    with pytest.raises(ScreenBusyError, match="another start"):
        rig.game.restart()
    assert read_note(rig.folder / FILE) == note and rig.api.count("close") == 0


def run_cli(monkeypatch, config, *argv) -> tuple[int, list]:
    seen = []
    monkeypatch.setattr(cli, "load_config", lambda _path: config)
    monkeypatch.setattr(cli, "setup_logging", lambda *_args, **_more: None)
    monkeypatch.setattr(cli, "_cmd_run", lambda args, *_rest: seen.append(args) or 0)
    return cli.main(list(argv)), seen


def test_a_dry_run_says_that_the_start_is_real(monkeypatch, window_config, capsys):
    code, seen = run_cli(monkeypatch, window_config, "run", "--dry-run", "--fix-screen")
    assert code == 0 and seen and "may really be restarted" in capsys.readouterr().out
    run_cli(monkeypatch, window_config, "run", "--dry-run")
    assert "really" not in capsys.readouterr().out


def test_the_emulator_refuses_the_switch(monkeypatch, default_data, tmp_path, capsys):
    default_data["bot"]["backend"] = "emulator"
    config = parse_config(default_data, tmp_path)
    for command in ("run", "start"):
        code, seen = run_cli(monkeypatch, config, command, "--fix-screen")
        assert code == 1 and not seen
        assert "--fix-screen works only with the game window" in capsys.readouterr().err


def test_the_watchdog_still_gives_up_on_a_game_that_stays_frozen(make, window_config, clock):
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.launched_on.clear()
    rig.api.frames = [rig.api.capture_client(HWND)]
    with pytest.raises((WatchdogGaveUp, ScreenChangesError)):
        turn(bot, clock, 3600)
    assert len(rig.launched_on) <= MAX_CHANGES
