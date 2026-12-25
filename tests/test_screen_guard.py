"""The way back after a bot that was killed: the helper process and the next command."""

import json
from dataclasses import replace

import pytest
from test_window_format import FULL_HD, WIDE, A, B, FakeScreens, screen

from cocbot.errors import ScreenBusyError, ScreenFixError, WindowError
from cocbot.geometry import Size
from cocbot.screen_guard import OUTPUT_FILE, READY, start_guard, watch
from cocbot.screen_modes import (
    FILE,
    Mode,
    Note,
    candidates,
    forget,
    mend,
    put_back,
    read_note,
    write_again,
    write_note,
)


def test_a_rate_that_is_called_59_or_60_is_the_same(clock):
    screens = FakeScreens(screen(replace(FULL_HD, rate=59)))
    assert put_back(screens, (screen(),), clock.sleep) and screens.calls == []


@pytest.mark.parametrize("size_too", [False, True])
def test_a_laptop_that_chooses_its_rate_itself_is_back(clock, size_too):
    stored = replace(FULL_HD, rate=120)
    screens = FakeScreens(screen(stored))
    before = screens.shown()
    screens.change(A, WIDE)
    shows = WIDE if size_too else FULL_HD

    def reset():
        screens.now[A] = screen(shows)

    screens.reset, screens.put = reset, lambda _screen: reset()
    assert put_back(screens, before, clock.sleep) is not size_too


def test_a_screen_whose_settings_cannot_be_read_does_not_keep_the_others_changed(clock):
    screens = FakeScreens()
    before = screens.shown()
    screens.change(A, WIDE)

    def stored():
        raise WindowError("EnumDisplaySettingsExW failed")

    screens.stored = stored
    put_back(screens, before, clock.sleep)
    assert screens.shown() == before


def test_a_tiny_mode_of_the_right_shape_is_not_used():
    laptop = Mode(1366, 768, 60, 32)
    tiny = [Mode(640, 400, 60, 32), Mode(320, 200, 60, 32)]
    assert candidates(laptop, [laptop, *tiny], Size(1200, 750)) == []
    # Not even when only the tiny one has the refresh rate of now.
    fast = replace(FULL_HD, rate=144)
    offered = [fast, Mode(640, 400, 144, 32), WIDE]
    assert candidates(fast, offered, Size(1200, 750)) == [WIDE]


@pytest.fixture
def left(tmp_path):
    """The file of a bot that was killed with the screen changed."""
    screens = FakeScreens()
    note = Note(4711, 1000.0, screens.shown(), {A: ((1680, 1050),)})
    write_note(tmp_path / FILE, note)
    assert read_note(tmp_path / FILE) == note
    screens.change(A, WIDE)
    return screens, tmp_path / FILE


def test_the_helper_puts_the_screen_back_when_the_bot_is_killed(left, clock, capsys):
    screens, path = left
    alive = iter([True, True, False])
    assert watch(path, 100, screens, alive=lambda _pid: next(alive), sleep=clock.sleep, clock=clock)
    assert screens.shown() == (screen(),) and not path.exists()
    assert capsys.readouterr().out.split()[0] == READY


def test_the_helper_does_not_wait_for_ever(left, clock):
    screens, path = left
    assert watch(path, 100, screens, alive=lambda _pid: True, sleep=clock.sleep, clock=clock)
    assert screens.shown() == (screen(),) and 100 <= clock() < 110


def test_the_helper_leaves_when_the_bot_has_done_it(left, clock):
    screens, path = left

    def alive(_pid):
        if clock() > 5:
            path.unlink(missing_ok=True)
        return True

    assert watch(path, 100, screens, alive=alive, sleep=clock.sleep, clock=clock)
    assert clock() < 10 and screens.now[A].mode == WIDE


def test_the_helper_goes_on_trying_until_windows_lets_it(left, clock, capsys):
    screens, path = left
    screens.stuck = True  # Windows is locked for two hours

    def sleep(seconds):
        clock.sleep(seconds)
        assert path.exists()
        screens.stuck = clock() < 7200

    assert watch(path, 1, screens, alive=lambda _pid: False, sleep=sleep, clock=clock)
    assert screens.shown() == (screen(),) and not path.exists()
    assert 7200 <= clock() < 7230 and len(screens.calls) < 5000
    assert len(capsys.readouterr().out.splitlines()) == 3  # not one line for each try


def test_the_helper_ends_when_the_user_has_chosen_a_size(left, clock):
    screens, path = left
    screens.stuck = True
    chosen = screen(Mode(1280, 720, 60, 32))

    def sleep(seconds):
        clock.sleep(seconds)
        if clock() > 600:
            screens.settings = (chosen,)
            screens.now[A] = chosen

    assert watch(path, 1, screens, alive=lambda _pid: False, sleep=sleep, clock=clock)
    assert screens.shown() == (chosen,) and not path.exists()


def test_the_helper_knows_a_size_that_the_bot_has_added(left, clock):
    screens, path = left
    note, odd = read_note(path), Mode(1600, 900, 60, 32)
    looks = []

    def alive(_pid):
        looks.append(1)
        if len(looks) == 2:
            screens.now[A] = screen(odd)
            write_again(path, replace(note, during={A: ((1680, 1050), (1600, 900))}))
        return len(looks) < 5

    assert watch(path, 100, screens, alive=alive, sleep=clock.sleep, clock=clock)
    assert len(looks) == 5 and screens.shown() == (screen(),) and not path.exists()


class Child:
    pid = 1

    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_the_helper_is_started_and_has_to_say_that_it_watches(tmp_path, clock):
    started = []

    def spawn(argv, root, output):
        started.append((argv[1:4], root))
        output.write_text(f"{READY}\n", encoding="utf-8")
        return Child()

    start_guard(tmp_path / FILE, tmp_path, 150, spawn=spawn, sleep=clock.sleep, clock=clock)
    argv = ["-m", "cocbot.screen_guard", str((tmp_path / FILE).resolve())]
    assert started == [(argv, tmp_path)]
    (tmp_path / OUTPUT_FILE).write_text("ImportError: not found", encoding="utf-8")
    for code in (1, None):  # it ends; it says nothing
        with pytest.raises(ScreenFixError, match="did not start"):
            start_guard(
                tmp_path / FILE, tmp_path, 150,
                spawn=lambda *_args, code=code: Child(code), sleep=clock.sleep, clock=clock,
            )  # fmt: skip


def test_the_next_command_mends_what_a_killed_bot_has_left(left):
    screens, path = left
    folder, sleep = path.parent, lambda _s: None
    mend(folder, lambda: screens, alive=lambda _pid: True, now=lambda: 999, sleep=sleep)
    assert screens.now[A].mode == WIDE  # that bot is still at it
    mend(folder, lambda: screens, alive=lambda _pid: False, now=lambda: 999, sleep=sleep)
    assert screens.shown() == (screen(),) and not path.exists()


def test_a_size_the_user_has_chosen_since_is_left_alone(left):
    screens, path = left
    chosen = Mode(1280, 720, 60, 32)
    screens.now[A] = screen(chosen)
    mend(path.parent, lambda: screens, alive=lambda _pid: False, sleep=lambda _s: None)
    assert screens.now[A].mode == chosen and not path.exists()


def test_a_size_that_windows_has_stored_is_the_choice_of_the_user(left):
    screens, path = left
    screens.settings = (screen(WIDE),)  # after a power cut: the size the bot had used, too
    calls = list(screens.calls)
    mend(path.parent, lambda: screens, alive=lambda _pid: False, sleep=lambda _s: None)
    assert screens.shown() == (screen(WIDE),) and screens.calls == calls and not path.exists()


@pytest.mark.parametrize(
    ("key", "value"),
    [("rate", "60"), ("rate", None), ("width", 1e400), ("height", [1]), ("turn", -1)],
)
def test_a_damaged_file_is_deleted_and_never_raises(left, key, value):
    screens, path = left
    data = json.loads(path.read_text(encoding="utf-8"))
    data["before"][0]["mode"][key] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    calls = list(screens.calls)
    mend(path.parent, lambda: screens, alive=lambda _pid: False, sleep=lambda _s: None)
    assert not path.exists() and screens.calls == calls


def test_a_file_that_cannot_be_read_at_this_moment_is_kept(left, monkeypatch):
    screens, path = left

    def busy(*_args, **_more):
        raise PermissionError("another process reads it")

    monkeypatch.setattr(type(path), "read_text", busy)
    mend(path.parent, lambda: screens)
    assert path.exists()


def test_a_screen_that_was_unplugged_does_not_make_the_way_back_fail(clock):
    beside = screen(FULL_HD, B, 1920, main=False)
    screens = FakeScreens(screen(), beside)
    before = screens.shown()
    screens.change(A, WIDE)
    screens.change(B, WIDE)
    # The main one goes: Windows moves the other to its place, and gives it its own size.
    del screens.now[A]
    screens.now[B] = screen(FULL_HD, B, 0)
    screens.settings = (beside,)
    calls = list(screens.calls)
    assert put_back(screens, before, clock.sleep) and screens.calls == calls


def test_a_second_bot_does_not_write_over_the_file_of_the_first(left):
    _screens, path = left
    first = read_note(path)
    with pytest.raises(ScreenBusyError, match="another start"):
        write_note(path, replace(first, pid=99))
    assert read_note(path) == first and list(path.parent.iterdir()) == [path]
    forget(path, replace(first, pid=99))
    assert path.exists()


def test_a_broken_file_or_none_changes_nothing(tmp_path):
    def never():
        raise AssertionError("no screen is looked at")

    mend(tmp_path, never)
    (tmp_path / FILE).write_text('{"pid": 1}', encoding="utf-8")
    mend(tmp_path, never)
    assert not (tmp_path / FILE).exists()
