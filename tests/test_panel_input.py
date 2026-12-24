"""Console input: records and text sequences become keys, clicks and the wheel."""

import io

import pytest

from cocbot.panel_input import (
    CTRL_C,
    ESC,
    ESC_S,
    MOUSE_OFF,
    MOUSE_ON,
    Click,
    ConsoleInput,
    KeyRecord,
    KeysOnly,
    MouseRecord,
    Nav,
    VtDecoder,
    Wheel,
    open_input,
)

# What a classic console starts with: QuickEdit and the flags beside it are on.
USUAL = 0x01F7
QUICK_EDIT = 0x0040
EXTENDED = 0x0080
MOUSE = 0x0010
VT = 0x0200


class FakeConsole:
    def __init__(self, *batches, mode=USUAL):
        self.batches = list(batches)
        self.mode = mode
        self.modes = []
        self.now = 0.0
        self.refuse = False
        self.flushed = 0

    def clock(self):
        return self.now

    def get_mode(self):
        return self.mode

    def set_mode(self, mode):
        self.modes.append(mode)
        self.mode = mode
        if self.refuse:
            self.refuse = False
            raise OSError("refused")

    def flush(self):
        self.flushed += 1

    def read(self, seconds):
        batch = self.batches.pop(0) if self.batches else None
        if batch is KeyboardInterrupt:
            raise KeyboardInterrupt
        if not batch:
            self.now += max(seconds, 0.001)
            return []
        return batch


def reader(*batches, mode=USUAL):
    console = FakeConsole(*batches, mode=mode)
    out = io.StringIO()
    return ConsoleInput(console, out, console.clock), console, out


def typed(text):
    return [KeyRecord(True, 0, char) for char in text]


def events(source, seconds=0.5):
    found = []
    while (event := source.wait(seconds)) is not None:
        found.append(event)
    return found


def press(x, y, buttons=1, flags=0):
    return MouseRecord(x, y, buttons, flags)


def wheel(delta):
    return MouseRecord(0, 0, (delta & 0xFFFF) << 16, 4)


# -- records -------------------------------------------------------------------------------


def test_keys_count_once_when_they_go_down():
    source, _, _ = reader([KeyRecord(True, 0x4A, "j"), KeyRecord(False, 0x4A, "j")])
    assert events(source) == ["j"]


def test_keys_without_a_character():
    keys = [KeyRecord(True, code, "\x00") for code in (0x26, 0x28, 0x21, 0x22, 0x24, 0x23, 0x10)]
    source, _, _ = reader(keys)
    assert events(source) == [
        Nav.UP, Nav.DOWN, Nav.PAGE_UP, Nav.PAGE_DOWN, Nav.HOME, Nav.END,
    ]  # fmt: skip


def test_a_click_is_the_left_button_going_down():
    source, _, _ = reader(
        [
            press(4, 7),  # down
            press(5, 7, flags=1),  # moved while it is held
            press(5, 7, buttons=3),  # the right button as well
            press(5, 7, buttons=0),  # up
            press(6, 8, buttons=2),  # right
            press(6, 8, buttons=0),
            press(9, 9, buttons=1, flags=2),  # the second half of a double click
            press(9, 9, buttons=0),
            press(1, 2),
        ]
    )
    assert events(source) == [Click(4, 7), Click(1, 2)]


def test_the_wheel_turns_down_the_list_and_adds_up_small_steps():
    source, _, _ = reader([wheel(-120), wheel(240), wheel(-40), wheel(-40), wheel(-40)])
    assert events(source) == [Wheel(1), Wheel(-2), Wheel(1)]


def test_nothing_happens_within_the_time():
    source, console, _ = reader()
    assert source.wait(1.0) is None
    assert 1.0 <= console.now < 1.1


def test_ctrl_c_is_a_key():
    source, _, _ = reader(KeyboardInterrupt, typed("x"))
    assert events(source) == [CTRL_C, "x"]


# -- text sequences ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\x1b[<0;10;5M\x1b[<0;10;5m", [Click(9, 4)]),
        ("\x1b[<16;1;1M", [Click(0, 0)]),  # with Ctrl held
        ("\x1b[<2;10;5M\x1b[<32;10;5M\x1b[<128;10;5M", []),  # right button, a move, extra
        ("\x1b[<64;1;1M\x1b[<65;1;1M\x1b[<66;1;1M", [Wheel(-1), Wheel(1)]),
        ("\x1b[<0;;5M", []),
        ("\x1b[M !j", [Click(0, 73)]),  # X10: the row of 74 is the letter j
        ("\x1b[M#!j", []),  # X10: a button went up
        ("\x1b[A\x1bOB\x1b[5~\x1b[6~\x1b[H\x1b[F",
         [Nav.UP, Nav.DOWN, Nav.PAGE_UP, Nav.PAGE_DOWN, Nav.HOME, Nav.END]),
        ("\x1b[200~7\x1b[201~", ["7"]),
        ("\x1b[24;5~j", ["j"]),
        ("\x1b\x1b[A", [ESC, Nav.UP]),
        ("\x1b[12\x1b[A", [Nav.UP]),
        ("\x1bj", [ESC, "j"]),
        ("\x1b", [ESC]),
        ("\x1b[<0;3", []),
    ],
)  # fmt: skip
def test_sequences(text, expected):
    source, _, _ = reader(typed(text))
    assert events(source) == expected


def test_a_sequence_in_two_parts():
    source, _, _ = reader(typed("\x1b[<0;1"), typed("0;5M"))
    assert events(source) == [Click(9, 4)]


def test_the_rest_of_a_sequence_that_waited_while_the_panel_painted():
    source, console, _ = reader(typed("a\x1b[<0;1"), typed("2;5M"), typed("b" + ESC), typed("[A"))
    assert source.wait(1.0) == "a"
    console.now += 0.3
    assert source.wait(1.0) == Click(11, 4)
    assert source.wait(1.0) == "b"
    console.now += 0.3
    assert events(source) == [Nav.UP]


def test_moves_of_the_mouse_do_not_hold_up_esc():
    moves = [[press(n, 1, buttons=0, flags=1)] for n in range(9)]
    source, console, _ = reader(typed(ESC), *moves)
    read = console.read

    def slowly(seconds):
        console.now += 0.02
        return read(seconds)

    console.read = slowly
    assert source.wait(1.0) == ESC and console.batches


def test_esc_is_known_after_a_moment():
    source, console, _ = reader(typed(ESC))
    assert source.wait(1.0) == ESC
    assert ESC_S <= console.now < 0.2


def test_an_endless_sequence_is_given_up():
    decoder = VtDecoder()
    for char in "\x1b[" + "1" * 100:
        decoder.feed(char)
    assert decoder.feed("j")[-1:] == ["j"]


# -- the mode of the console ---------------------------------------------------------------


def test_the_mouse_is_read_only_while_it_is_asked_for():
    source, console, out = reader(mode=USUAL | VT)
    assert console.modes == []
    assert source.mouse(True)
    assert console.mode & MOUSE and console.mode & EXTENDED
    assert not console.mode & (QUICK_EDIT | VT)
    assert console.flushed == 1
    assert source.mouse(True) and len(console.modes) == 1
    assert not source.mouse(False)
    assert console.mode == USUAL | VT
    assert out.getvalue() == MOUSE_ON + MOUSE_OFF


def test_close_brings_the_mode_back_once():
    source, console, _ = reader()
    source.mouse(True)
    source.close()
    source.close()
    assert console.mode == USUAL and len(console.modes) == 2


def test_the_mode_comes_back_when_the_window_cannot_be_written_to():
    source, console, out = reader()
    source.mouse(True)
    out.close()
    with pytest.raises(ValueError):
        source.close()
    assert console.mode == USUAL


def test_a_console_that_does_not_tell_its_quick_edit_gets_the_usual_one():
    source, console, _ = reader(mode=0x0007)
    source.mouse(True)
    source.mouse(False)
    assert console.modes[-2] & QUICK_EDIT and console.modes[-2] & EXTENDED
    assert console.mode == 0x0007


def test_a_refused_mode_is_taken_back_and_numbers_remain():
    source, console, _ = reader()
    console.refuse = True
    assert not source.mouse(True)
    assert console.mode == USUAL


def test_what_was_pressed_before_the_page_does_not_count():
    source, _, _ = reader(typed("ab"))
    assert source.wait(0.1) == "a"
    source.mouse(True)
    assert events(source) == []


# -- the fallback --------------------------------------------------------------------------


def test_without_a_console_the_old_key_reader_stays():
    def broken():
        raise OSError("no console")

    source = open_input(io.StringIO(), lambda: lambda seconds: "7", broken)
    assert isinstance(source, KeysOnly)
    assert source.wait(1.0) == "7"
    assert not source.mouse(True)
    source.close()


def test_the_old_key_reader_is_not_touched_when_the_console_works():
    def keys():
        raise AssertionError("two readers would steal from each other")

    assert isinstance(open_input(io.StringIO(), keys, FakeConsole), ConsoleInput)
