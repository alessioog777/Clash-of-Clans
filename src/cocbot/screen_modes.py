"""The sizes a screen can show, and the way back to the one it had. No Win32 calls here.

A change of the screen is never stored in Windows, so a restart of the PC ends it in any case.
Before a change ``screen_before.json`` says how all screens were; it is deleted once they are
like that again. Whoever finds it later (``screen_guard``, the next command) can put them
back. There is one such file for each user of Windows, not for each bot folder: the bots
share the screens.
"""

import contextlib
import json
import logging
import os
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Protocol

from cocbot.errors import BotError, ScreenBusyError, WindowError
from cocbot.events import error_text, format_event
from cocbot.geometry import Size
from cocbot.proc import is_alive
from cocbot.window_fit import same_shape

log = logging.getLogger(__name__)

FILE = "screen_before.json"
BACK_TRIES = 6
BACK_WAIT_S = 1.0
_FILE_TRIES = 10
_FILE_WAIT_S = 0.05
# 59.94 Hz is sometimes called 59 and sometimes 60.
_RATE_SLACK = 1
_MAX_PID = 2**32 - 1


def user_folder() -> Path:
    """Where the file is: the same place for every bot folder of this user."""
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / "AppData" / "Local") / "cocbot"


@dataclass(frozen=True)
class Mode:
    width: int
    height: int
    # Pictures per second; bits per pixel; how the screen is turned (0 to 3 quarters).
    rate: int
    bits: int
    turn: int = 0

    @property
    def size(self) -> Size:
        return Size(self.width, self.height)


@dataclass(frozen=True)
class Shown:
    """One screen of the desktop, with its place on it."""

    device: str
    x: int
    y: int
    main: bool
    mode: Mode


class ScreenApi(Protocol):
    """What Windows does with the screens. Tests use a fake. All may raise ``WindowError``."""

    def shown(self) -> tuple[Shown, ...]: ...

    def stored(self) -> tuple[Shown, ...]:
        """How Windows itself would set the screens."""
        ...

    def modes(self, device: str) -> list[Mode]: ...

    def of_window(self, hwnd: int) -> str:
        """The device of the screen the window is on."""
        ...

    def change(self, device: str, mode: Mode) -> None:
        """Until this process ends or it is changed back."""
        ...

    def put(self, screen: Shown) -> None: ...

    def reset(self) -> None:
        """Every screen as ``stored`` says."""
        ...


# The short side of the smallest mode that is used: 320x200 and 640x400 have the shape too.
SMALLEST = 720


def _same_rate(a: Mode, b: Mode) -> bool:
    return abs(a.rate - b.rate) <= _RATE_SLACK


def candidates(now: Mode, modes: Iterable[Mode], shape: Size) -> list[Mode]:
    """The modes of the wanted ``shape``, the best first: the same refresh rate, then the
    size nearest to the present one."""
    good = {
        mode
        for mode in modes
        if same_shape(mode.size, shape)
        and mode.turn == now.turn
        and mode.bits == now.bits
        and min(mode.width, mode.height) >= SMALLEST
    }

    def distance(mode: Mode) -> tuple[bool, int, int, int]:
        away = abs(mode.width - now.width) + abs(mode.height - now.height)
        return not _same_rate(mode, now), away, abs(mode.rate - now.rate), -mode.width

    return sorted(good, key=distance)


def same_sizes(a: Iterable[Shown], b: Iterable[Shown]) -> bool:
    """Whether every screen that is in both has the same size. The rate does not count: some
    laptops change it by themselves."""
    others = {screen.device: screen.mode for screen in b}
    return all(
        (one.mode.size, one.mode.turn) == (others[one.device].size, others[one.device].turn)
        for one in a
        if one.device in others
    )


def same_layout(a: Iterable[Shown], b: Iterable[Shown]) -> bool:
    """Whether the screens are set alike. One that was plugged in or out does not count, and
    then the places of the others do not either: Windows moves them."""
    here, there = ({screen.device: screen for screen in each} for each in (a, b))
    if not same_sizes(here.values(), there.values()):
        return False
    same_set = here.keys() == there.keys()
    return all(
        _same_rate(here[device].mode, there[device].mode)
        and (not same_set or (here[device].x, here[device].y) == (there[device].x, there[device].y))
        for device in here.keys() & there.keys()
    )


def put_back(
    api: ScreenApi, before: tuple[Shown, ...], sleep: Callable[[float], None] = time.sleep
) -> bool:
    """Set the screens as Windows has them stored; a change of ours never is. ``before``: how
    they were, which is as good. Tried several times; False when it did not work. A rate that
    stays another one is no failure when the sizes are right: some laptops choose it."""
    for number in range(BACK_TRIES):
        try:
            stored = _stored_or_reset(api)
            if _is_back(api, before, stored):
                return True
            if number % 2 == 0:
                api.reset()
            else:
                _put_each(api, stored)
            if _is_back(api, before, stored):
                return True
        except WindowError as exc:
            log.warning(format_event("screen_back_failed", error=error_text(exc)))
        sleep(BACK_WAIT_S)
    try:
        now, stored = api.shown(), api.stored()
    except WindowError:
        return False
    if not (same_sizes(stored, now) or same_sizes(before, now)):
        return False
    log.warning(format_event("screen_back_other_rate", rates=[each.mode.rate for each in now]))
    return True


def _stored_or_reset(api: ScreenApi) -> tuple[Shown, ...]:
    """``api.stored``. One screen that cannot be read must not keep the others changed."""
    try:
        return api.stored()
    except WindowError:
        with contextlib.suppress(WindowError):
            api.reset()
        raise


def _is_back(api: ScreenApi, before: tuple[Shown, ...], stored: tuple[Shown, ...]) -> bool:
    now = api.shown()
    return same_layout(stored, now) or same_layout(before, now)


def _put_each(api: ScreenApi, screens: tuple[Shown, ...]) -> None:
    now = {screen.device: screen for screen in api.shown()}
    same_set = now.keys() == {screen.device for screen in screens}
    for screen in screens:
        if screen.device in now:
            here = now[screen.device]
            api.put(screen if same_set else replace(screen, x=here.x, y=here.y))


@dataclass(frozen=True)
class Note:
    """What ``screen_before.json`` says."""

    # The process that changes the screen, and when it is done at the latest (epoch).
    pid: int
    until: float
    before: tuple[Shown, ...]
    # The sizes it may have set, by device.
    during: Mapping[str, tuple[tuple[int, int], ...]]

    def ours(self, shown: Iterable[Shown]) -> bool:
        """Whether a screen still has a size of ours: another one was chosen by the user. So
        was ours when Windows has it stored; ``put_back`` leaves that alone."""
        return any(
            (screen.mode.width, screen.mode.height) in self.during.get(screen.device, ())
            for screen in shown
        )

    def same_start(self, other: "Note") -> bool:
        """``during`` may have grown meanwhile (``write_again``)."""
        return (self.pid, self.until) == (other.pid, other.until)


def write_note(path: Path, note: Note) -> None:
    """Raises ``ScreenBusyError`` when there is one already: only one bot at a time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(asdict(note), indent=1), encoding="utf-8")
        os.link(tmp, path)  # complete at once, and never over another one
    except FileExistsError as exc:
        raise another_start() from exc
    finally:
        tmp.unlink(missing_ok=True)


def write_again(path: Path, note: Note) -> None:
    """``note`` has grown. Never raises: this process knows it in any case."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")

    def write() -> None:
        tmp.write_text(json.dumps(asdict(note), indent=1), encoding="utf-8")
        tmp.replace(path)

    if error := _insist(write):
        log.warning(format_event("screen_note_old", error=error_text(error)))
        tmp.unlink(missing_ok=True)


def _insist(act: Callable[[], None]) -> OSError | None:
    """Windows refuses to touch a file for the moment another process reads it."""
    error = None
    for _ in range(_FILE_TRIES):
        try:
            act()
            return None
        except OSError as exc:
            error = exc
            time.sleep(_FILE_WAIT_S)
    return error


def another_start() -> ScreenBusyError:
    return ScreenBusyError(
        "another start of the game seems to be changing the size of the screen right now, so it "
        "was not changed again"
    )


def _whole(value: object, low: int = 0, high: int = _MAX_PID) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"not a number between {low} and {high}: {value!r}")
    return value


def _screen(data: dict) -> Shown:
    mode = data["mode"]
    names = ("width", "height", "rate", "bits", "turn")
    device, main = data["device"], data["main"]
    if not isinstance(device, str) or not isinstance(main, bool):
        raise ValueError("not a screen")
    x, y = (_whole(data[key], -(2**31), 2**31 - 1) for key in ("x", "y"))
    return Shown(device, x, y, main, Mode(*(_whole(mode[name]) for name in names)))


def _parse(text: str) -> Note | None:
    """None: it is damaged."""
    try:
        data = json.loads(text)
        during = {
            device: tuple((_whole(width), _whole(height)) for width, height in sizes)
            for device, sizes in data["during"].items()
        }
        until = data["until"]
        if type(until) not in (int, float):
            return None
        before = tuple(_screen(each) for each in data["before"])
        return Note(_whole(data["pid"], 1), float(until), before, during)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def read_note(path: Path) -> Note | None:
    """None: there is none, it is damaged, or it cannot be read at this moment."""
    try:
        return _parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget(path: Path, note: Note) -> None:
    """Delete the file, unless it is about another change by now. One that stays does no harm:
    a size that is not ours is left alone."""

    def delete() -> None:
        there = read_note(path)
        if there is None or there.same_start(note):
            path.unlink(missing_ok=True)

    if error := _insist(delete):
        log.warning(format_event("screen_note_stays", error=error_text(error)))


def undo(
    path: Path, note: Note, api: ScreenApi, sleep: Callable[[float], None] = time.sleep
) -> bool:
    """Put the screens back and forget ``note``. False: it did not work."""
    try:
        ours = note.ours(api.shown())
    except WindowError:
        ours = True  # ``put_back`` asks again
    if ours and not put_back(api, note.before, sleep):
        return False
    forget(path, note)
    return True


def mend(
    folder: Path,
    api: Callable[[], ScreenApi],
    *,
    alive: Callable[[int], bool] = is_alive,
    now: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Finish what a bot that was killed has left. Does nothing without its file, and never
    raises: it is only an extra before a command. False: a screen does not go back."""
    path = folder / FILE
    if not path.exists():
        return True
    try:
        note = _parse(path.read_text(encoding="utf-8", errors="replace"))
        if note is None:
            log.warning(format_event("screen_note_damaged"))
            path.unlink(missing_ok=True)
            return True
        if note.pid != os.getpid() and now() < note.until and alive(note.pid):
            return True  # it is still at it
        done = undo(path, note, api(), sleep)
    except (BotError, OSError) as exc:
        log.warning(format_event("screen_mend_failed", error=error_text(exc)))
        return True
    log.warning(format_event("screen_mended", done=done))
    return done
