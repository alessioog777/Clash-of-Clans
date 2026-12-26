"""Keys, left clicks and the wheel of the console ``cocbot panel`` runs in.

``ConsoleInput`` reads the input records of the Windows console. The classic console and
the ones behind a pseudo console (Windows Terminal, the terminal of the Claude desktop app)
hand clicks over as mouse records; where a terminal sends them as text instead (SGR or X10
sequences), ``VtDecoder`` reads that. ``KeysOnly`` stands in where neither is possible.

The mouse is read only between ``mouse(True)`` and ``mouse(False)``: a console that reports
clicks cannot select text for copying ("QuickEdit"), so the rest of the panel leaves it be.
Do not mix this reader with ``msvcrt``: each would swallow what the other waits for.

Besides ``win32`` the only module that uses ``ctypes``. It reads the console it runs in and
never sends anything to a window.
"""

import ctypes
import sys
import time
from collections import deque
from collections.abc import Callable, Iterable
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, TextIO

CTRL_C = "\x03"
ESC = "\x1b"
# Ctrl+C arrives between two waits, so no wait is longer than this.
SLICE_S = 0.05
# An Esc with nothing behind it for so long is the key, not the start of a sequence.
ESC_S = 0.05
# ``WindowsKeys`` asks for a key so often.
KEY_POLL_S = 0.05
_BATCH = 128
_MAX_SEQUENCE = 32
# A key that is held down longer than the panel looks away does not flood it.
_MAX_REPEAT = 5
_NOTCH = 120

# Input modes of the console.
_MOUSE_INPUT = 0x0010
_INSERT_MODE = 0x0020
_QUICK_EDIT = 0x0040
_EXTENDED_FLAGS = 0x0080
_VT_INPUT = 0x0200
# For terminals that send clicks as text or wait to be asked: button presses, SGR numbers.
MOUSE_ON = "\x1b[?1000h\x1b[?1006h"
MOUSE_OFF = "\x1b[?1006l\x1b[?1000l"


class Nav(Enum):
    """Keys that are no character."""

    UP = "up"
    DOWN = "down"
    PAGE_UP = "page_up"
    PAGE_DOWN = "page_down"
    HOME = "home"
    END = "end"


@dataclass(frozen=True)
class Click:
    """The left button went down. Column and row count from 0 at the top left of the window."""

    x: int
    y: int


@dataclass(frozen=True)
class Wheel:
    """Notches of the wheel; positive: towards the user, further down the list."""

    notches: int


Event = str | Nav | Click | Wheel


@dataclass(frozen=True)
class KeyRecord:
    down: bool
    code: int
    char: str
    repeat: int = 1


@dataclass(frozen=True)
class MouseRecord:
    # In the cells of the window, not of the scrolled buffer behind it.
    x: int
    y: int
    buttons: int
    flags: int


_NAV_CODES = {
    0x21: Nav.PAGE_UP, 0x22: Nav.PAGE_DOWN, 0x23: Nav.END, 0x24: Nav.HOME,
    0x26: Nav.UP, 0x28: Nav.DOWN,
}  # fmt: skip
_NAV_SEQUENCES = {
    "A": Nav.UP, "B": Nav.DOWN, "H": Nav.HOME, "F": Nav.END,
    "1~": Nav.HOME, "4~": Nav.END, "5~": Nav.PAGE_UP, "6~": Nav.PAGE_DOWN,
}  # fmt: skip


class VtDecoder:
    """Turns characters into events; a sequence it does not know is swallowed whole, so its
    letters and digits are never taken for keys."""

    def __init__(self) -> None:
        self._held = ""

    @property
    def pending(self) -> bool:
        return bool(self._held)

    def feed(self, char: str) -> list[Event]:
        if not self._held:
            if char == ESC:
                self._held = char
                return []
            return [char]
        if self._held == ESC and char not in "[O":
            self._held = ""
            return [ESC, *self.feed(char)]
        if char == ESC:  # the last sequence broke off
            self._held = char
            return []
        self._held += char
        text = self._held
        if text.startswith("\x1b[M"):
            if len(text) < 6:
                return []
            self._held = ""
            button, x, y = (ord(c) - 32 for c in text[3:])
            return _button(button, x, y, pressed=button & 3 != 3)
        if len(text) > 2 and "@" <= char <= "~":
            self._held = ""
            return _sequence(text[2:])
        if len(text) > _MAX_SEQUENCE:
            self._held = ""
        return []

    def give_up(self) -> list[Event]:
        """Nothing followed: a lone Esc is the key, anything else broke off."""
        held, self._held = self._held, ""
        return [ESC] if held == ESC else []


def _sequence(body: str) -> list[Event]:
    if body.startswith("<") and body[-1] in "Mm":
        try:
            button, x, y = (int(part) for part in body[1:-1].split(";"))
        except ValueError:
            return []
        return _button(button, x, y, pressed=body[-1] == "M")
    nav = _NAV_SEQUENCES.get(body)
    return [] if nav is None else [nav]


def _button(button: int, x: int, y: int, *, pressed: bool) -> list[Event]:
    """A mouse report: bits 0-1 the button, 2-4 held keys, 5 a move, 6 the wheel, 7 extra."""
    kind = button & ~0b11100
    if kind in (64, 65):
        return [Wheel(-1 if kind == 64 else 1)]
    if kind == 0 and pressed and x > 0 and y > 0:
        return [Click(x - 1, y - 1)]
    return []


class ConsoleApi(Protocol):
    """What ``ConsoleInput`` needs from the operating system. Everything raises ``OSError``."""

    def get_mode(self) -> int: ...

    def set_mode(self, mode: int) -> None: ...

    def flush(self) -> None: ...

    def read(self, seconds: float) -> Iterable[KeyRecord | MouseRecord]:
        """The records that are there within ``seconds``; empty when there are none."""
        ...


class InputSource(Protocol):
    """What the panel reads from."""

    def wait(self, seconds: float) -> Event | None: ...

    def mouse(self, on: bool) -> bool:
        """Report clicks and the wheel from now on, or no more. True: clicks are reported."""
        ...

    def close(self) -> None: ...


class ConsoleInput:
    def __init__(
        self, api: ConsoleApi, out: TextIO, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._api = api
        self._out = out
        self._clock = clock
        self._events: deque[Event] = deque()
        self._vt = VtDecoder()
        self._fed_at = 0.0
        self._buttons = 0
        self._wheel = 0
        # The mode of the console before ``mouse(True)``; None: it is not changed.
        self._saved: int | None = None

    def wait(self, seconds: float) -> Event | None:
        """The next event within ``seconds``, or None. Ctrl+C is a key."""
        until = self._clock() + seconds
        try:
            while not self._events:
                left = until - self._clock()
                records = list(self._api.read(max(0.0, min(SLICE_S, left))))
                now = self._clock()
                # The rest of a sequence may have waited here while the panel painted.
                for record in records:
                    self._events += self._decode(record, now)
                if self._vt.pending and now - self._fed_at >= ESC_S:
                    self._events += self._vt.give_up()
                if not self._events and now >= until:
                    return None
            return self._events.popleft()
        except KeyboardInterrupt:
            return CTRL_C

    def mouse(self, on: bool) -> bool:
        if on == (self._saved is not None):
            return on
        if not on:
            self._restore()
            return False
        try:
            self._saved = mode = self._api.get_mode()
            self._api.set_mode((mode | _MOUSE_INPUT | _EXTENDED_FLAGS) & ~(_QUICK_EDIT | _VT_INPUT))
            # What was pressed before was not meant for the page that opens now.
            self._api.flush()
        except OSError:
            self._restore()  # a mode that is refused may still have been taken over in part
            return False
        self._events.clear()
        self._buttons = self._wheel = 0
        self._ask(MOUSE_ON)
        return True

    def close(self) -> None:
        self.mouse(False)

    def _restore(self) -> None:
        saved, self._saved = self._saved, None
        if saved is None:
            return
        try:
            self._ask(MOUSE_OFF)
        finally:
            try:
                if not saved & _EXTENDED_FLAGS:
                    # The console did not say whether QuickEdit was on: Windows' own default.
                    self._api.set_mode(saved | _EXTENDED_FLAGS | _QUICK_EDIT | _INSERT_MODE)
                self._api.set_mode(saved)
            except OSError:
                pass  # the console is gone, and its mode with it

    def _ask(self, sequence: str) -> None:
        self._out.write(sequence)
        self._out.flush()

    def _decode(self, record: KeyRecord | MouseRecord, now: float) -> list[Event]:
        if isinstance(record, MouseRecord):
            return self._mouse(record)
        if not record.down:
            return []
        if record.char in ("", "\x00"):
            nav = _NAV_CODES.get(record.code)
            return [] if nav is None else [nav] * min(record.repeat, _MAX_REPEAT)
        self._fed_at = now
        return self._vt.feed(record.char)

    def _mouse(self, record: MouseRecord) -> list[Event]:
        if record.flags == 4:
            # The high word is the signed way of the wheel; a touchpad sends parts of a notch.
            way = record.buttons >> 16 & 0xFFFF
            self._wheel += way - 0x10000 if way & 0x8000 else way
            notches = int(self._wheel / _NOTCH)
            self._wheel -= notches * _NOTCH
            return [Wheel(-notches)] if notches else []
        before, self._buttons = self._buttons, record.buttons & 0xFFFF
        # Flag 0 is a button going down or up; 1 a move, 2 the second half of a double click.
        if record.flags == 0 and record.buttons & 1 and not before & 1:
            return [Click(record.x, record.y)] if record.x >= 0 and record.y >= 0 else []
        return []


class KeysOnly:
    """The key reader of before, for a console whose records cannot be read: no mouse, no
    arrow keys. Everything on the enemy page works with characters, too."""

    def __init__(self, wait: Callable[[float], str | None]) -> None:
        self._wait = wait

    def wait(self, seconds: float) -> Event | None:
        return self._wait(seconds)

    def mouse(self, on: bool) -> bool:
        return False

    def close(self) -> None:
        pass


def open_input(
    out: TextIO,
    keys: Callable[[], Callable[[float], str | None]],
    make: Callable[[], ConsoleApi] | None = None,
) -> InputSource:
    """The input of this process' console. ``keys`` makes the wait function to fall back on;
    it is only called when it is needed."""
    if make is None and sys.platform != "win32":
        return KeysOnly(keys())
    try:
        api = (make or WindowsConsole)()
        api.get_mode()
    except OSError:
        return KeysOnly(keys())
    return ConsoleInput(api, out)


class _Key(ctypes.Structure):
    _fields_ = [
        ("down", wintypes.BOOL),
        ("repeat", wintypes.WORD),
        ("code", wintypes.WORD),
        ("scan", wintypes.WORD),
        ("char", wintypes.WCHAR),
        ("held", wintypes.DWORD),
    ]


class _Mouse(ctypes.Structure):
    _fields_ = [
        ("at", wintypes._COORD),
        ("buttons", wintypes.DWORD),
        ("held", wintypes.DWORD),
        ("flags", wintypes.DWORD),
    ]


class _Either(ctypes.Union):
    _fields_ = [("key", _Key), ("mouse", _Mouse)]


class _Record(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("event", _Either)]


class _Screen(ctypes.Structure):
    _fields_ = [
        ("size", wintypes._COORD),
        ("cursor", wintypes._COORD),
        ("attributes", wintypes.WORD),
        ("window", wintypes.SMALL_RECT),
        ("largest", wintypes._COORD),
    ]


class WindowsConsole:
    """``ConsoleApi`` of kernel32."""

    _KEY, _MOUSE = 1, 2
    _WAIT_TIMEOUT = 0x102

    def __init__(self) -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle, dword_p = wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)
        signatures = {
            "GetStdHandle": (handle, [wintypes.DWORD]),
            "GetConsoleMode": (wintypes.BOOL, [handle, dword_p]),
            "SetConsoleMode": (wintypes.BOOL, [handle, wintypes.DWORD]),
            "FlushConsoleInputBuffer": (wintypes.BOOL, [handle]),
            "WaitForSingleObject": (wintypes.DWORD, [handle, wintypes.DWORD]),
            "ReadConsoleInputW": (
                wintypes.BOOL, [handle, ctypes.POINTER(_Record), wintypes.DWORD, dword_p],
            ),
            "GetConsoleScreenBufferInfo": (wintypes.BOOL, [handle, ctypes.POINTER(_Screen)]),
        }  # fmt: skip
        for name, (result, arguments) in signatures.items():
            function = getattr(kernel, name)
            function.restype, function.argtypes = result, arguments
        self._kernel = kernel
        self._in = kernel.GetStdHandle(0xFFFFFFF6)  # -10: standard input
        self._out = kernel.GetStdHandle(0xFFFFFFF5)  # -11: standard output
        self._records = (_Record * _BATCH)()

    @staticmethod
    def _check(ok: int) -> None:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def get_mode(self) -> int:
        mode = wintypes.DWORD()
        self._check(self._kernel.GetConsoleMode(self._in, ctypes.byref(mode)))
        return mode.value

    def set_mode(self, mode: int) -> None:
        self._check(self._kernel.SetConsoleMode(self._in, mode))

    def flush(self) -> None:
        self._check(self._kernel.FlushConsoleInputBuffer(self._in))

    def read(self, seconds: float) -> list[KeyRecord | MouseRecord]:
        state = self._kernel.WaitForSingleObject(self._in, int(seconds * 1000))
        if state == self._WAIT_TIMEOUT:
            return []
        self._check(state == 0)
        count = wintypes.DWORD()
        # Never waits: the wait above says there is a record, and nobody else reads.
        self._check(
            self._kernel.ReadConsoleInputW(self._in, self._records, _BATCH, ctypes.byref(count))
        )
        found: list[KeyRecord | MouseRecord] = []
        origin: tuple[int, int] | None = None
        for record in self._records[: count.value]:
            if record.kind == self._KEY:
                key = record.event.key
                found.append(KeyRecord(bool(key.down), key.code, key.char, key.repeat))
            elif record.kind == self._MOUSE:
                mouse = record.event.mouse
                origin = origin or self._origin()
                x, y = mouse.at.X - origin[0], mouse.at.Y - origin[1]
                found.append(MouseRecord(x, y, mouse.buttons, mouse.flags))
        return found

    def _origin(self) -> tuple[int, int]:
        """The buffer cell at the top left of the window; mouse records count in the buffer."""
        screen = _Screen()
        self._check(self._kernel.GetConsoleScreenBufferInfo(self._out, ctypes.byref(screen)))
        return screen.window.Left, screen.window.Top


class WindowsKeys:
    """Key presses of a Windows console, without waiting for Enter."""

    def __init__(
        self,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        import msvcrt

        self._console = msvcrt
        self._sleep = sleep
        self._clock = clock

    def wait(self, seconds: float) -> str | None:
        """The next key within ``seconds``; None when none was pressed. Ctrl+C is a key."""
        until = self._clock() + seconds
        try:
            while not self._console.kbhit():
                if self._clock() >= until:
                    return None
                self._sleep(KEY_POLL_S)
            key = self._console.getwch()
            if key in ("\x00", "\xe0"):  # arrow and function keys come in two parts
                self._console.getwch()
                return None
            return key
        except KeyboardInterrupt:
            return CTRL_C
