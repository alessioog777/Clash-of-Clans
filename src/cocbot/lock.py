"""One cocbot process at a time sends input to the game.

``cocbot run`` and ``cocbot scout`` both tap on what a frame showed a moment ago: a tap of
one that lands on a screen the other opened would hit whatever lies there. Every command
that sends input therefore holds a lock file for as long as it runs. The lock is a byte
range lock of the operating system, so it is gone when the process ends, however it ends.
"""

import os
import sys
from pathlib import Path
from types import TracebackType

from cocbot.errors import InputBusyError, InputError

LOCK_FILE_NAME = "input.lock"
_mine: set[Path] = set()  # the directories whose lock this process holds


def _try_lock(fd: int) -> bool:
    """Lock the first byte of ``fd`` without waiting; False when another handle has it."""
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:  # pragma: no cover - the bot runs on Windows
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def is_held(directory: Path) -> bool:
    """Whether some process holds the lock of ``directory``. Never takes it, so a command
    that starts at this moment is not refused because of the look."""
    try:
        with (directory / LOCK_FILE_NAME).open("rb", buffering=0) as handle:
            if sys.platform == "win32":
                handle.read(1)  # a locked byte range cannot be read by others
                return False
            if not _try_lock(handle.fileno()):  # pragma: no cover - the bot runs on Windows
                return True
            return False  # pragma: no cover
    except PermissionError:
        return True
    except OSError:
        return False


def held_by_another(directory: Path) -> bool:
    """Whether another process holds the lock: this one does not play itself."""
    return directory not in _mine and is_held(directory)


class InputLock:
    """Context manager: holds ``directory/input.lock`` or raises ``InputBusyError``."""

    def __init__(self, directory: Path, what: str) -> None:
        self.path = directory / LOCK_FILE_NAME
        self._what = what
        self._fd: int | None = None

    def __enter__(self) -> "InputLock":
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        except OSError as exc:
            raise InputError(f"cannot open the lock file {self.path}: {exc}") from exc
        if not _try_lock(fd):
            os.close(fd)
            raise InputBusyError(
                f"another cocbot command is sending input to the game (lock file "
                f"{self.path}): stop it before {self._what}"
            )
        self._fd = fd
        _mine.add(self.path.parent)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # Closing the handle releases the lock; the file itself stays.
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
            _mine.discard(self.path.parent)
