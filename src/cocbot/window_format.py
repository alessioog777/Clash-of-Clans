"""Start the game while the screen is 16:10, so that its picture is 16:10.

The game keeps the shape the screen had when it was started, also when the size of the screen
changes afterwards (measured on 25.12.). So the screen is changed for the few seconds until
the window of the game exists, and put back at once. The bot itself puts it back, also after
an error or Ctrl+C. For a bot that is killed there are the helper ``screen_guard``, Windows
(the change is a temporary one of this process) and the next command (``screen_modes.mend``).
"""

import logging
import os
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from cocbot.errors import (
    NoScreenModeError,
    ScreenBusyError,
    ScreenChangesError,
    ScreenFixError,
    ScreenNotRestoredError,
    WindowError,
)
from cocbot.events import error_text, format_event
from cocbot.geometry import Size
from cocbot.screen_guard import START_S, start_guard
from cocbot.screen_modes import (
    FILE,
    Mode,
    Note,
    ScreenApi,
    Shown,
    another_start,
    candidates,
    forget,
    mend,
    same_sizes,
    undo,
    write_again,
    write_note,
)
from cocbot.window_fit import is_wide, same_shape

log = logging.getLogger(__name__)

# So many modes of one screen are tried when Windows refuses the first.
MODE_TRIES = 4
# When the screen was changed so often within an hour, a new start does not cure the game: the
# flicker has to end.
MAX_CHANGES = 6
HOUR_S = 3600.0
# Screens go dark for a moment, and Windows arranges its windows anew.
SWITCHED_S = 2.0
# The helper waits so much longer than a start of the game may take.
_SPARE_S = 60.0
_NOT_DONE = "the game was not brought into the 16:10 shape"


@dataclass(frozen=True)
class Plan:
    """What a start of the game needs. ``changes``: the screens to change, each with the
    modes to try; empty when they have the right shape already."""

    devices: frozenset[str]
    changes: Mapping[str, Sequence[Mode]]


class ScreenFormat:
    def __init__(
        self,
        api: ScreenApi,
        shape: Size,
        folder: Path,
        root: Path,
        start_s: float,
        *,
        guard: Callable[[Path, Path, float], None] = start_guard,
        sleep: Callable[[float], None] = time.sleep,
        wall: Callable[[], float] = time.time,
    ) -> None:
        """``start_s``: how long closing and starting the game may take at most."""
        self._api = api
        self._shape = shape
        self._path = folder / FILE
        self._root = root
        self._seconds = start_s + _SPARE_S
        self._guard = guard
        self._sleep = sleep
        self._wall = wall
        # The screen the game was on when it was last seen.
        self._home: str | None = None
        # The sets of screens it was started with since it had the right shape.
        self._tried: set[frozenset[str]] = set()
        # When the screen was changed within the last hour.
        self._changed: deque[float] = deque()
        # A start could not set the screen back, and Windows was locked: ``finish``.
        self.left = False

    def _targets(self, hwnd: int | None) -> list[Shown]:
        """The main screen and the one the game is on: it is not known which of the two the
        game asks when it starts."""
        if hwnd is not None:
            self._home = self._api.of_window(hwnd)
        return [each for each in self._api.shown() if each.main or each.device == self._home]

    def good(self, hwnd: int) -> None:
        """The picture has the right shape."""
        self._home = self._api.of_window(hwnd)
        self._tried.clear()

    def may_help(self, hwnd: int | None) -> bool:
        """False: the game was started with these screens already, and it did not help."""
        return frozenset(each.device for each in self._targets(hwnd)) not in self._tried

    def only_wide(self) -> bool:
        """The main screen is 16:9 and has no 16:10 mode: the bot plays on it as it is."""
        try:
            main = next((each for each in self._api.shown() if each.main), None)
            if main is None or not is_wide(main.mode.size):
                return False
            return not candidates(main.mode, self._api.modes(main.device), self._shape)
        except WindowError:
            return False  # ``plan`` says what is wrong

    def plan(self, hwnd: int | None) -> Plan:
        """Raises ``ScreenFixError`` or ``ScreenBusyError`` before anything was changed."""
        self.finish()
        if self._path.exists():
            raise another_start()
        targets = self._targets(hwnd)
        changes: dict[str, Sequence[Mode]] = {}
        missing: list[Shown] = []
        wrong = [each for each in targets if not same_shape(each.mode.size, self._shape)]
        if wrong or not targets:
            self._require_free()
        for screen in wrong:
            modes = candidates(screen.mode, self._api.modes(screen.device), self._shape)
            if modes:
                changes[screen.device] = modes[:MODE_TRIES]
            else:
                missing.append(screen)
        if len(missing) == len(targets):
            sizes = ", ".join(str(each.mode.size) for each in missing)
            upright = any(each.mode.height > each.mode.width for each in missing)
            hint = "; it is turned upright, the bot needs landscape" if upright else ""
            raise NoScreenModeError(f"the screen ({sizes or 'none'}) has no 16:10 mode{hint}")
        if changes:
            self._require_calm()
        return Plan(frozenset(each.device for each in targets), changes)

    def finish(self) -> bool:
        """Undo what an earlier start has left. The helper does it, too, but only later while
        this process lives. Returns whether this one had left something."""
        if not mend(self._path.parent, lambda: self._api, now=self._wall, sleep=self._sleep):
            raise _not_back(())
        left, self.left = self.left, False
        return left

    def _require_free(self) -> None:
        """A size that is not the one Windows has stored belongs to another program. A change
        of ours would take it away from that program, and the way back would not be known."""
        now, stored = self._api.shown(), self._api.stored()
        if same_sizes(now, stored):
            return
        sizes, usual = (", ".join(str(s.mode.size) for s in each) for each in (now, stored))
        raise ScreenBusyError(
            f"the screen shows {sizes} instead of {usual}, probably because of a full-screen "
            "program, so its size was not changed and the game was not started; close that "
            "program, or choose the size of the screen once more in the display settings of "
            "Windows, and start the bot again"
        )

    def _require_calm(self) -> None:
        while self._changed and self._wall() - self._changed[0] >= HOUR_S:
            self._changed.popleft()
        if len(self._changed) >= MAX_CHANGES:
            raise ScreenChangesError(
                f"the screen was already changed {MAX_CHANGES} times within an hour and the game "
                "still needs new starts, so it was not changed again"
            )

    @contextmanager
    def guarded(self, plan: Plan) -> Iterator[Callable[[], None]]:
        """Everything is ready to change the screen: the helper watches. The body gets the
        function that does it, once the game is closed. The screens are as before afterwards."""
        self._tried.add(plan.devices)
        if not plan.changes:
            yield lambda: None
            return
        before = self._api.shown()
        during = {
            device: tuple((mode.width, mode.height) for mode in modes)
            for device, modes in plan.changes.items()
        }
        note = Note(os.getpid(), self._wall() + START_S + self._seconds, before, during)
        try:
            write_note(self._path, note)
        except OSError as exc:
            raise ScreenFixError(
                f"{_NOT_DONE}: the present size of the screen could not be written down "
                f"({exc}), so it was not changed"
            ) from exc
        changed_at: list[float] = []

        def switch() -> None:
            self._require_free()  # the helper and the way out of the game took a while
            changed_at.append(self._wall())
            self._changed.append(changed_at[0])
            self._switch(plan.changes, reached)

        def reached(device: str, size: Size) -> None:
            """Windows has set a size nobody asked for: whoever puts the screen back has to
            know that it is not the choice of the user."""
            nonlocal note
            sizes = (*during[device], (size.width, size.height))
            during[device] = sizes
            note = replace(note, during=dict(during))
            write_again(self._path, note)

        try:
            self._guard(self._path, self._root, self._seconds)
            self._require_free()
            yield switch
        except BaseException as exc:
            if not self._back(note, changed_at) and isinstance(exc, Exception):
                raise _not_back(before) from exc
            raise
        if not self._back(note, changed_at):
            raise _not_back(before)

    def _switch(
        self, changes: Mapping[str, Sequence[Mode]], reached: Callable[[str, Size], None]
    ) -> None:
        done = [self._change(device, modes, reached) for device, modes in changes.items()]
        if not any(done):
            raise ScreenFixError(f"{_NOT_DONE}: Windows refused to change the size of the screen")
        self._sleep(SWITCHED_S)

    def _change(
        self, device: str, modes: Sequence[Mode], reached: Callable[[str, Size], None]
    ) -> bool:
        for mode in modes:
            try:
                self._api.change(device, mode)
                now = next((s.mode.size for s in self._api.shown() if s.device == device), None)
            except WindowError as exc:
                log.warning(format_event("screen_refused", size=mode.size, error=error_text(exc)))
                continue
            if now == mode.size:
                log.info(format_event("screen_changed", size=mode.size, rate=mode.rate))
                return True
            log.warning(format_event("screen_refused", size=mode.size, error=f"it has {now}"))
            if now is not None:
                reached(device, now)
        return False

    def _back(self, note: Note, changed_at: list[float]) -> bool:
        """The file stays when it does not work: the helper goes on trying."""
        if not changed_at:
            forget(self._path, note)
            return True
        done = undo(self._path, note, self._api, self._sleep)
        if done:
            took_s = float(self._wall() - changed_at[0])
            log.info(format_event("screen_back", size=self._sizes(), changed_s=took_s))
        else:
            self.left = True
            log.error(format_event("screen_not_back"))
        return done

    def _sizes(self) -> str:
        try:
            return ",".join(str(each.mode.size) for each in self._api.shown())
        except WindowError:
            return "unknown"


def _not_back(before: tuple[Shown, ...]) -> ScreenNotRestoredError:
    sizes = ", ".join(str(each.mode.size) for each in before)
    return ScreenNotRestoredError(
        f"the screen could not be set back{' to ' if sizes else ''}{sizes}: set it in the display "
        "settings of Windows, or restart the PC"
    )


# -- taps that arrive ------------------------------------------------------------------------


class WakeApi(Protocol):
    def foreground(self) -> int: ...

    def minimize(self, hwnd: int) -> None: ...

    def open_active(self, hwnd: int) -> None: ...

    def show(self, hwnd: int) -> None: ...


# After a start with a changed screen taps did not arrive before the window had been given the
# focus, minimized and opened by hand (25.12.; which of them helps is not known). After a plain
# start it happens only sometimes, and the same steps cured it (25.12.). This list is the one
# place to change that; () does nothing.
#   "open"      open the window and give it the focus
#   "minimize"  minimize it: Windows gives the focus back to the window that had it before
#   "show"      open it without the focus
WAKE_STEPS: tuple[str, ...] = ("minimize", "open", "minimize", "show")
# The window is there long before the game has loaded; how long to wait is not measured.
WAKE_AFTER_S = 3.0
WAKE_STEP_S = 0.7


class Waker:
    def __init__(
        self,
        api: WakeApi,
        sleep: Callable[[float], None] = time.sleep,
        steps: Sequence[str] | None = None,
    ) -> None:
        known = {"open": api.open_active, "minimize": api.minimize, "show": api.show}
        self._steps = [(name, known[name]) for name in (WAKE_STEPS if steps is None else steps)]
        self._api = api
        self._sleep = sleep

    def former(self) -> int:
        """The window the user works in. To be asked before the game is started."""
        return self._api.foreground()

    def wake(self, hwnd: int, former: int, after_s: float = WAKE_AFTER_S) -> None:
        """Whether taps arrive cannot be asked, and a tap for a test could hit anything: the
        game is still loading. So the log says after each step who has the focus:
        ``got_focus=False`` or ``focus_back=False`` is where to look when taps are ignored."""
        self._sleep(after_s)
        got = False
        for name, step in self._steps:
            step(hwnd)
            self._sleep(WAKE_STEP_S)
            front = self._api.foreground()
            got = got or front == hwnd
            log.info(format_event("window_wake_step", step=name, focus=_who(front, hwnd, former)))
        front = self._api.foreground()
        done = ",".join(name for name, _step in self._steps) or "none"
        log.info(
            format_event("window_woken", steps=done, got_focus=got, focus_back=front == former)
        )


def _who(front: int, hwnd: int, former: int) -> str:
    if front == hwnd:
        return "game"
    if front == former:
        return "former"
    return "other" if front else "nobody"
