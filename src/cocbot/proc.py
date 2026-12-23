"""Running external commands. This is the only module that imports ``subprocess``."""

import logging
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cocbot.errors import CommandTimeout, ToolNotFoundError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CommandResult:
    """Outcome of one finished external command. Output is raw bytes."""

    argv: tuple[str, ...]
    returncode: int
    stdout: bytes
    stderr: bytes
    duration_s: float


Runner = Callable[[Sequence[str], float], CommandResult]

# Windows: the right to ask whether a process has ended; no process has the given id.
_SYNCHRONIZE = 0x00100000
_ERROR_INVALID_PARAMETER = 87
_KILL_WAIT_S = 5.0


def run_command(argv: Sequence[str], timeout_s: float) -> CommandResult:
    """Run ``argv`` without a shell and return its result.

    A non-zero return code is returned, not raised: ldconsole exits with 0 even when it
    only prints its usage text, so callers judge success themselves.

    Output is captured in temporary files, not pipes. A pipe is only at its end once every
    process holding it has exited, so a long-lived process started by the tool (the adb
    daemon, the emulator started by ``ldconsole launch``) would block the read far past
    ``timeout_s``. With files only the tool itself is waited for.
    """
    args = [str(item) for item in argv]
    if not args or not args[0]:
        raise ValueError("argv must not be empty")
    if timeout_s <= 0:
        raise ValueError("timeout_s must be positive")
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    started = time.monotonic()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                shell=False,
                creationflags=creationflags,
            )
        except FileNotFoundError as exc:
            raise ToolNotFoundError(f"executable not found: {args[0]}") from exc
        except OSError as exc:
            # The path exists but is a directory, not a program, or access is denied.
            raise ToolNotFoundError(f"cannot execute {args[0]}: {exc}") from exc
        try:
            returncode = process.wait(timeout_s)
        except subprocess.TimeoutExpired as exc:
            _kill(process)
            raise CommandTimeout(args, timeout_s) from exc
        except BaseException:
            _kill(process)
            raise
        out.seek(0)
        err.seek(0)
        stdout = out.read()
        stderr = err.read()
    duration = time.monotonic() - started
    log.debug("ran %s -> exit %d in %.2f s", args, returncode, duration)
    return CommandResult(
        argv=tuple(args),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        duration_s=duration,
    )


def _kill(process: subprocess.Popen) -> None:
    """Kill the direct child and reap it, without ever waiting for long."""
    process.kill()
    try:
        process.wait(_KILL_WAIT_S)
    except subprocess.TimeoutExpired:
        log.warning("process %d did not exit after being killed", process.pid)


def is_alive(pid: int) -> bool:
    """Whether a process with the id ``pid`` exists and has not ended. True when that is
    not known, e.g. for a process of another user."""
    if sys.platform != "win32":  # pragma: no cover - the bot runs on Windows
        return (Path("/proc") / str(pid)).exists() or not Path("/proc").exists()
    import _winapi  # what ``subprocess`` itself uses

    try:
        handle = _winapi.OpenProcess(_SYNCHRONIZE, False, pid)
    except OSError as exc:
        return exc.winerror != _ERROR_INVALID_PARAMETER  # "there is no such id"
    try:
        return _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_OBJECT_0
    finally:
        _winapi.CloseHandle(handle)


class Child(Protocol):
    """A process started by ``start_detached``."""

    pid: int

    def poll(self) -> int | None:
        """The exit code, or None while it runs."""
        ...


def start_detached(argv: Sequence[str], cwd: Path, output: Path) -> Child:
    """Start ``argv`` without a window, on a console of its own: it lives on when the
    terminal of this process is closed, and gets none of its Ctrl+C. What it prints
    replaces the file ``output``."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as out:
        try:
            return subprocess.Popen(
                [str(item) for item in argv],
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                shell=False,
                creationflags=flags,
                start_new_session=sys.platform != "win32",
            )
        except OSError as exc:
            raise ToolNotFoundError(f"cannot execute {argv[0]}: {exc}") from exc
