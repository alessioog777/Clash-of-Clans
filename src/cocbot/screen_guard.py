"""A small process that watches a bot while the screen has another size.

``python -m cocbot.screen_guard FILE SECONDS``: when the bot is gone, however it ended, or
needs longer than ``SECONDS``, the screens are put back as ``FILE`` (``screen_modes.Note``)
says. It ends as soon as the bot has done that itself and deleted the file.
"""

import sys
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.errors import BotError, ScreenFixError
from cocbot.proc import Child, is_alive, start_detached
from cocbot.screen_modes import Note, ScreenApi, read_note, undo
from cocbot.win32_place import Win32Screens

OUTPUT_FILE = "screen_guard.log"
READY = "ready"
LOOK_S = 0.5
# Starting Python takes long on a busy PC.
START_S = 60.0
# When a screen does not go back it tries again so often at once, and then slowly for as long
# as it takes: Windows may refuse for hours, for example while it is locked.
QUICK_ROUNDS = 10
SLOW_S = 10.0


def watch(
    path: Path,
    seconds: float,
    api: ScreenApi,
    *,
    alive: Callable[[int], bool] = is_alive,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Ends when the screens are back or the user has chosen another size. Returns False when
    ``path`` says nothing."""
    note = read_note(path)
    if note is None:
        return False
    print(READY, flush=True)
    until = clock() + seconds
    while alive(note.pid) and clock() < until:
        if _done(path, note, sleep):
            return True
        note = _latest(path, note)
        sleep(LOOK_S)
    tries, last = 0, ""
    while True:
        if _done(path, note, sleep):
            return True
        note = _latest(path, note)
        try:
            if undo(path, note, api, sleep):
                print(f"put the screen back (tries: {tries + 1})", flush=True)
                return True
            said = "the screen does not go back, trying on"
        except (BotError, OSError) as exc:
            said = f"error: {exc}"
        if said != last:  # it may go on for hours
            print(said, flush=True)
        tries, last = tries + 1, said
        sleep(LOOK_S if tries < QUICK_ROUNDS else SLOW_S)


def _done(path: Path, note: Note, sleep: Callable[[float], None]) -> bool:
    """Whether the file is gone, or is about another change by now. One that another program
    reads for a moment cannot be read either: that says nothing."""
    if _about(path, note):
        return False
    sleep(LOOK_S)
    return not path.exists() or (read_note(path) is not None and not _about(path, note))


def _about(path: Path, note: Note) -> bool:
    there = read_note(path)
    return there is not None and there.same_start(note)


def _latest(path: Path, note: Note) -> Note:
    """The bot adds a size when Windows has set one nobody asked for."""
    there = read_note(path)
    return note if there is None or not there.same_start(note) else there


def start_guard(
    path: Path,
    root: Path,
    seconds: float,
    *,
    spawn: Callable[[list[str], Path, Path], Child] = start_detached,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Start the process and wait until it watches. Raises ``ScreenFixError``."""
    output = path.with_name(OUTPUT_FILE)
    argv = [sys.executable, "-m", "cocbot.screen_guard", str(path.resolve()), f"{seconds:g}"]
    child = spawn(argv, root, output)
    until = clock() + START_S
    while True:
        try:
            if READY in output.read_text(encoding="utf-8", errors="replace").split():
                return
        except OSError:
            pass  # not there yet
        if child.poll() is not None or clock() >= until:
            raise ScreenFixError(
                "the game was not brought into the 16:10 shape: the helper that puts the "
                f"screen back did not start (see {output}), so the screen was not changed"
            )
        sleep(LOOK_S)


if __name__ == "__main__":
    sys.exit(0 if watch(Path(sys.argv[1]), float(sys.argv[2]), Win32Screens()) else 1)
