"""A lock of Windows while the screen is changed, and other things that come in between."""

from types import SimpleNamespace

import pytest
from test_screen_busy import PLAYED, loop, right, run_cli, turn, user_plays
from test_window_format import FULL_HD, HWND, WAKE_STEPS, WIDE, A, FakeScreens, Rig, screen

from cocbot import cli, screen_wait
from cocbot.errors import (
    ScreenBusyError,
    ScreenFixError,
    ScreenNotRestoredError,
    SessionLocked,
)
from cocbot.geometry import Size
from cocbot.screen_guard import watch
from cocbot.screen_modes import FILE, Mode, Note, read_note, user_folder, write_note
from cocbot.screen_wait import LIMIT_S, RETRY_S
from cocbot.state import Screen
from cocbot.vision import Classification

ODD = Mode(1600, 900, 60, 32)


@pytest.fixture
def make(window_config, clock):
    return lambda **more: Rig(window_config, clock, **more)


def lock(rig, locked=True) -> None:
    """Windows refuses every change of a screen while it is locked."""
    rig.api.locked = rig.screens.stuck = locked
    rig.screens.refused = {WIDE.size, Size(1280, 800)} if locked else set()


def lock_at(rig, moment) -> None:
    """Lock once, when the game is asked to close, or while its window is awaited."""
    if moment == "window":
        rig.at_launch = lambda: (lock(rig), setattr(rig, "at_launch", lambda: None))
        return
    real = rig.api.close

    def close(hwnd):
        real(hwnd)
        lock(rig)
        rig.api.close = real

    rig.api.close = close


def hang(rig) -> None:
    rig.api.frames = [rig.api.capture_client(HWND)]
    rig.api.calls.clear()


# -- a lock ------------------------------------------------------------------------------------


@pytest.mark.parametrize("moment", ["close", "window"])
def test_a_lock_during_a_restart_only_pauses_the_run(make, window_config, clock, moment):
    rig = make()
    bot = loop(rig, window_config, clock, lock_state=rig.session.lock_state)
    bot.startup()
    hang(rig)
    lock_at(rig, moment)
    turn(bot, clock, 600)
    assert bot.locked_since is not None and rig.api.count("close") == 1
    assert (rig.folder / FILE).exists() == (moment == "window")  # left to the helper
    lock(rig, False)
    rig.api.frames.clear()
    rig.wake.calls.clear()
    if moment == "window":
        bot.tick()  # at once, not only when the helper has waited long enough
        assert rig.as_before() and tuple(rig.wake.calls) == WAKE_STEPS
    turn(bot, clock, 300)
    assert rig.as_before() and rig.game.is_running() and rig.session.connect().size


@pytest.mark.parametrize("moment", ["close", "window"])
def test_a_lock_at_the_first_start_only_pauses_the_run(make, window_config, clock, moment):
    rig = make()

    def sleep(seconds):
        clock.sleep(seconds)
        if clock() > 1000 and rig.api.locked:
            lock(rig, False)

    lock_at(rig, moment)
    bot = loop(rig, window_config, clock, lock_state=rig.session.lock_state, sleep=sleep)
    bot.startup()
    assert 1000 < clock() < 1100 and rig.as_before() and rig.launched_on[-1] == {A: WIDE.size}
    assert tuple(rig.wake.calls) == WAKE_STEPS


def test_the_helper_does_it_after_the_unlock_when_the_command_has_ended(make, clock):
    rig = make()
    lock_at(rig, "window")
    with pytest.raises(SessionLocked):
        rig.session.start()
    path = rig.folder / FILE
    assert rig.screens.now[A].mode == WIDE and path.exists()

    def sleep(seconds):
        clock.sleep(seconds)
        if clock() > 1000:
            lock(rig, False)

    assert watch(path, 1, rig.screens, alive=lambda _pid: False, sleep=sleep, clock=clock)
    assert rig.as_before()


def test_a_screen_that_is_still_not_back_pauses_while_locked_and_is_said_afterwards(make):
    rig = make()
    lock_at(rig, "window")
    with pytest.raises(SessionLocked):
        rig.session.start()
    for act in (rig.game.is_foreground, rig.session.connect, rig.session.stop, rig.session.start):
        with pytest.raises(SessionLocked):
            act()
    rig.api.locked = False  # Windows still refuses
    for act in (rig.game.is_foreground, rig.session.connect, rig.session.start):
        # Not that another start is going on: there is none.
        with pytest.raises(ScreenNotRestoredError, match="could not be set back: set it"):
            act()


def test_time_in_which_windows_is_locked_does_not_end_the_wait(make, window_config, clock):
    rig = make()
    bot = loop(rig, window_config, clock, lock_state=rig.session.lock_state)
    bot.startup()
    rig.api.windows[0].visible = False
    user_plays(rig)
    turn(bot, clock, 120)
    rig.api.locked = True
    turn(bot, clock, 4 * 3600)
    rig.api.locked = False
    turn(bot, clock, LIMIT_S - 900)
    with pytest.raises(ScreenBusyError):
        turn(bot, clock, 1800)


# -- a size nobody asked for -------------------------------------------------------------------


def odd_sizes(rig) -> None:
    def change(device, mode):
        rig.screens.calls.append(("change", device, mode.size))
        rig.screens.now[device] = screen(ODD)

    rig.screens.change = change


def test_a_size_that_windows_has_chosen_itself_is_undone(make):
    rig = make()
    odd_sizes(rig)
    with pytest.raises(ScreenFixError, match="refused"):
        rig.session.start()
    assert rig.as_before() and rig.launched_on == [{A: FULL_HD.size}]


def test_the_helper_undoes_it_too(make, clock):
    rig = make()
    odd_sizes(rig)
    rig.screens.stuck = True
    with pytest.raises(ScreenNotRestoredError):
        rig.session.start()
    path = rig.folder / FILE
    assert (1600, 900) in read_note(path).during[A] and rig.screens.now[A].mode == ODD
    rig.screens.stuck = False
    assert watch(path, 1, rig.screens, alive=lambda _pid: False, sleep=clock.sleep, clock=clock)
    assert rig.as_before() and [each.name for each in rig.folder.glob(f"{FILE}*")] == []


# -- a full-screen program ---------------------------------------------------------------------


def test_a_full_screen_program_that_starts_while_the_game_closes(make):
    rig = make()
    right(rig)
    real = rig.api.close
    rig.api.close = lambda hwnd: (real(hwnd), user_plays(rig))
    with pytest.raises(ScreenBusyError) as info:
        rig.game.restart()
    assert rig.screens.calls == [] and rig.screens.shown() == (PLAYED,)
    assert not (rig.folder / FILE).exists() and not rig.game.is_running()
    # True for a game that is closed now, and without such a program.
    assert "left as it" not in str(info.value) and "probably" in str(info.value)
    assert "once more in the display settings of Windows" in str(info.value)


def test_a_postponed_session_restart_keeps_the_connection(make, window_config, clock):
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    device = bot._device
    user_plays(rig)
    with pytest.raises(ScreenBusyError):
        bot._restart_emulator()
    assert device is not None and bot._device is device and rig.game.is_running()


def test_a_postponed_restart_for_a_dialog_does_not_count(make, window_config, clock):
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.api.calls.clear()
    user_plays(rig)
    bot.state.screen = Screen.DISCONNECTED
    for _ in range(window_config.watchdog.max_dialog_restarts_per_hour + 2):
        bot._restart_for_dialog(clock())
        clock.sleep(60)
    assert rig.api.count("close") == 0 and bot.state.total_game_restarts == 0
    user_plays(rig, False)
    bot._restart_for_dialog(clock())
    assert rig.api.count("close") == 1 and bot.state.total_game_restarts == 1


@pytest.mark.parametrize("ends", ["calm", "restart"])
def test_the_next_wait_begins_at_zero(make, window_config, clock, monkeypatch, ends):
    monkeypatch.setattr(screen_wait, "LIMIT_S", 1800)
    rig = make()
    bot = loop(rig, window_config, clock)
    bot.startup()
    rig.launched_on.clear()
    window = rig.api.windows[0]
    window.visible = False
    user_plays(rig)
    turn(bot, clock, 1500)
    if ends == "calm":
        village = Classification(Screen.VILLAGE, 1.0, ())
        bot._classifier = SimpleNamespace(classify=lambda _frame: village)
        window.visible = True
        turn(bot, clock, RETRY_S + 60)
    else:
        user_plays(rig, False)
        while not rig.launched_on:
            bot.tick()
            clock.sleep(10)
        user_plays(rig)
    window.visible = False
    turn(bot, clock, 1200)
    with pytest.raises(ScreenBusyError):
        turn(bot, clock, 1200)


# -- the next command --------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["start", "run", "panel"])
def test_the_next_command_puts_the_screen_back(monkeypatch, window_config, command):
    screens = FakeScreens()
    path = user_folder() / FILE
    path.unlink(missing_ok=True)
    write_note(path, Note(4711, 0.0, screens.shown(), {A: ((1680, 1050),)}))
    screens.change(A, WIDE)
    monkeypatch.setattr(cli, "Win32Screens", lambda: screens)
    session = SimpleNamespace(start=lambda: None, connect=lambda: None)
    monkeypatch.setattr(cli, "build_window_session", lambda *_args, **_more: session)
    monkeypatch.setattr(cli, "cmd_app", lambda *_args, **_more: 0)
    assert run_cli(monkeypatch, window_config, command)[0] == 0
    assert screens.shown() == (screen(),) and not path.exists()
