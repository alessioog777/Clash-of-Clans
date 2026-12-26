"""The panel's part of the automatic update (``launcher/Cocbot.cs`` does the installing).

Only when the panel was started by Cocbot.exe. A thread looks for a newer release about once
an hour. When there is one, a running bot is asked to stop as with the stop key, that is
between two routines, never in a battle; what kind of run it was is noted in
``<logs>/resume.json``. Then the panel ends with ``EXIT_UPDATE``, the launcher installs the
release and starts the panel again, and that one starts the same kind of run again.
"""

import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

from cocbot.control_files import RUN_SWITCHES, ControlAction
from cocbot.events import error_text, format_event
from cocbot.panel_run import Earlier, Mode, Runs, RunStatus, RunView

log = logging.getLogger("cocbot.panel")

EXIT_UPDATE = 75
RESUME_FILE = "resume.json"
# Older than this it says nothing about now any more.
RESUME_MAX_S = 7200.0
URL = "https://github.com/alessioog777/Clash-of-Clans/releases/latest/download/version.txt"
FIRST_CHECK_S = 60.0
CHECK_EVERY_S = 3600.0
# The launcher found nothing to install although this panel did: not again for a while.
NOT_NOW = "*"
NOT_NOW_S = 21600.0
_TIMEOUT_S = 20.0
_MAX_BYTES = 4096


def fetch_latest(url: str = URL) -> str:
    """The version of the newest release. Raises ``OSError`` or ``ValueError``."""
    with urllib.request.urlopen(url, timeout=_TIMEOUT_S) as answer:
        text = answer.read(_MAX_BYTES).decode("utf-8")
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "version" and value.strip():
            return value.strip()
    raise ValueError("no version in the release file")


class Updater:
    """``tick`` once per look of the panel; True: end the panel with ``EXIT_UPDATE`` now."""

    def __init__(
        self,
        runs: Runs,
        directory: Path,
        current: str,
        *,
        skip: str = "",
        latest: Callable[[], str] = fetch_latest,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._runs = runs
        self._path = directory / RESUME_FILE
        self._current = current
        self._skip = skip
        self._latest = latest
        self._clock = clock
        self._found = ""
        # For the user: when the last answer came, and a release that did not start here.
        self.checked_at: float | None = None
        self.refused = ""
        self._earlier: Earlier | None = None
        self._ordered = False

    def watch(self) -> None:
        """Start looking for releases in the background."""
        threading.Thread(target=self._watch, name="updates", daemon=True).start()

    def _watch(self) -> None:
        time.sleep(NOT_NOW_S if self._skip == NOT_NOW else FIRST_CHECK_S)
        while not self._found:
            self.check()
            time.sleep(CHECK_EVERY_S)

    def check(self) -> None:
        try:
            version = self._latest()
        except (OSError, ValueError) as exc:
            log.info(format_event("update_check", status="failed", error=error_text(exc)))
            return
        self.checked_at = self._clock()
        self.refused = version if version == self._skip else ""
        if version not in (self._current, self._skip):
            log.info(format_event("update_found", version=version, current=self._current))
            self._found = version

    def tick(self, view: RunView, *, busy: bool) -> bool:
        """``busy``: the user is in the middle of something (a question, a war job)."""
        if not self._found:
            return False
        if view.status is RunStatus.STOPPED:
            if busy:
                return False
            if self._earlier is not None:
                self._note(self._earlier)
            return True
        if self._ordered or busy or view.waiting is not None:
            return False
        if view.status is not RunStatus.RUNNING or view.mode is Mode.WAR:
            return False  # paused, just starting, or another program has the game
        earlier = self._runs.earlier()
        try:
            if earlier is None or not self._runs.request(ControlAction.STOP):
                return False
        except OSError as exc:
            log.warning(format_event("update_stop_failed", error=error_text(exc)))
            return False
        self._earlier, self._ordered = earlier, True
        self._note(earlier)  # now already: the window may be closed before the bot is done
        return False

    def user_acted(self, *, leaving: bool = False) -> None:
        """The user started, stopped or changed the run: nothing is started again. When the
        user closes the terminal the stop ordered here is taken back, so the bot goes on; a
        bot that has already stopped for it goes on when Cocbot is opened the next time."""
        earlier, ordered = self._earlier, self._ordered
        self._earlier, self._ordered = None, False
        if not ordered:
            return
        if leaving and earlier is not None and self._stays_off():
            self._note(earlier)
        else:
            self._path.unlink(missing_ok=True)

    def _stays_off(self) -> bool:
        """The stop ordered here has happened, or cannot be taken back any more."""
        view = self._runs.look()
        if view.waiting is not ControlAction.STOP:
            return view.status is RunStatus.STOPPED
        try:
            return not self._runs.request(ControlAction.RESUME)
        except OSError as exc:
            log.warning(format_event("update_resume_failed", error=error_text(exc)))
            return True

    @property
    def earlier(self) -> Earlier | None:
        """The run that was stopped here and is to go on afterwards."""
        return self._earlier

    @property
    def found(self) -> str:
        """The newer version that is about to be installed; "" when there is none."""
        return self._found

    @property
    def message(self) -> str:
        """For the panel while the bot finishes what it is doing."""
        if not self._ordered:
            return ""
        return "Neue Version: Der Bot macht noch fertig, dann geht es von selbst weiter."

    def _note(self, earlier: Earlier) -> None:
        data = {"at": self._clock(), "flags": earlier.flags, "dry_run": earlier.dry_run}
        try:
            self._path.write_text(json.dumps(data), encoding="utf-8")
        except OSError as exc:
            log.warning(format_event("update_resume_failed", error=error_text(exc)))


def take_resume(directory: Path, now: float) -> Earlier | None:
    """The run to start again after an update, once: the note is gone afterwards."""
    path = directory / RESUME_FILE
    try:
        text = path.read_text(encoding="utf-8")
        path.unlink()
        data = json.loads(text)
        flags, dry_run, at = tuple(data["flags"]), data["dry_run"], data["at"]
        fresh = 0 <= now - at <= RESUME_MAX_S
        # Ranked battles are never noted: they start only when the user says so.
        known = all(flag in RUN_SWITCHES and flag != "--ranked" for flag in flags)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if not (fresh and known) or type(dry_run) is not bool:
        return None
    return Earlier(flags, dry_run, "")


def make_updater(
    runs: Runs, directory: Path, root: Path, env: Mapping[str, str] = os.environ
) -> Updater | None:
    """None when the panel was not started by Cocbot.exe."""
    if env.get("COCBOT_LAUNCHER") != "1":
        return None
    try:
        current = (root / "version.txt").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return Updater(runs, directory, current, skip=env.get("COCBOT_SKIP_UPDATE", ""))
