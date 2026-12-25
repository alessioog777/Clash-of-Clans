"""The window itself: Microsoft Edge (or Chrome) without tabs and address bar.

It gets a profile folder of its own, so it neither touches the user's browser nor its
settings, and the panel can tell whether it is still open.
"""

import logging
import os
import sys
import time
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path

from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.proc import Child, start_detached

log = logging.getLogger("cocbot.panel")

SIZE = (1100, 760)
_FOLDERS = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
_PROGRAMS = (
    Path("Microsoft/Edge/Application/msedge.exe"),
    Path("Google/Chrome/Application/chrome.exe"),
)
# No welcome page, no sign-in, nothing that goes on after the window is closed.
_FLAGS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-mode",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-extensions",
    "--disable-sync",
    "--lang=en",
    # The sound for a problem, when the user has switched it on, also after an update.
    "--autoplay-policy=no-user-gesture-required",
)
# The browser keeps this file open, and Windows deletes it with the browser's last process.
_IN_USE = "lockfile"
# Edge may start itself once more: its first process has ended, and the file is still to come.
HAND_OVER_S = 20.0


def find_programs(env: Mapping[str, str] = os.environ) -> list[Path]:
    """The browsers that can show a page as a window, the best one first."""
    found = []
    for program in _PROGRAMS:
        paths = (Path(env[name]) / program for name in _FOLDERS if env.get(name))
        found += [path for path in paths if path.is_file()][:1]
    return found


def arguments(program: Path, profile: Path, url: str) -> list[str]:
    width, height = SIZE
    return [
        str(program),
        f"--app={url}",
        f"--user-data-dir={profile}",
        f"--window-size={width},{height}",
        *_FLAGS,
    ]


class Browser:
    """Opens windows. ``skip`` turns to the next browser when one never showed the page."""

    def __init__(
        self,
        folder: Path,
        *,
        programs: Callable[[], list[Path]] = find_programs,
        spawn: Callable[[list[str], Path, Path], Child] = start_detached,
        default: Callable[[str], bool] = webbrowser.open,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._profiles = folder
        self._programs = list(programs())
        self._spawn = spawn
        self._default = default
        self._profile: Path | None = None
        self._child: Child | None = None
        self._clock = clock
        # When the started process was last seen; None once the file was there.
        self._starting_at: float | None = None

    def _profile_of(self, program: Path) -> Path:
        """Edge and Chrome do not share one."""
        return (self._profiles / program.stem).resolve()

    def take_up(self) -> None:
        """The window of before an update is still open: know its browser again."""
        for program in self._programs:
            if (self._profile_of(program) / _IN_USE).exists():
                self._profile = self._profile_of(program)
                return

    def open(self, url: str) -> bool:
        """False: no browser at all could be started."""
        while self._programs:
            program = self._programs[0]
            profile = self._profile_of(program)
            try:
                profile.mkdir(parents=True, exist_ok=True)
                output = profile / "output.log"
                self._child = self._spawn(arguments(program, profile, url), profile, output)
            except (BotError, OSError) as exc:
                log.warning(format_event("window_failed", error=error_text(exc)))
                self._programs.pop(0)
                continue
            self._profile = profile
            self._starting_at = self._clock()
            return True
        self._profile = None
        try:
            return bool(self._default(url))
        except (webbrowser.Error, OSError) as exc:
            log.warning(format_event("window_failed", error=error_text(exc)))
            return False

    def skip(self) -> bool:
        """Do not use the last browser again. False: the default one was the last."""
        if self._profile is None:
            return False
        self._programs.pop(0)
        return True

    def running(self) -> bool | None:
        """Whether the browser with our profile runs; None: the default one, not known.

        The process that was started may hand the page over to another one and end. On a
        busy PC it takes a while to get as far as the file."""
        if self._profile is None or sys.platform != "win32":
            return None
        if (self._profile / _IN_USE).exists():
            self._starting_at = None
            return True
        if self._child is not None and self._child.poll() is None:
            if self._starting_at is not None:
                self._starting_at = self._clock()
            return True
        return self._starting_at is not None and self._clock() - self._starting_at < HAND_OVER_S
