"""Saving frames of screens the classifier does not know, to cut templates from later.

The game now runs in English, and some of its screens were never captured in English (the
notification question, the star bonus window, a lost battle). Such a screen is "unknown" (or a plain
"system_dialog"): nothing is tapped, the watchdog decides. To collect them during a live
run, the supervisor hands every classified frame to ``UnknownDump``, which writes a few of
them to ``captures/unknown/`` (gitignored: full frames show player names).

A frame is saved when the unknown stretch it belongs to has lasted ``settle_s`` (a fade
between two known screens is unknown for a moment and is not worth a file), once per
stretch, at most once per ``quiet_s`` and at most ``max_per_run`` times per run. Saving
never raises: a full disk costs a warning, not the run.
"""

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.state import Screen

log = logging.getLogger(__name__)

# The screens whose frames are worth keeping: nothing (or only the generic dialog shape)
# was recognised.
DUMPED_SCREENS = frozenset({Screen.UNKNOWN, Screen.SYSTEM_DIALOG})
SUBDIR = "unknown"
# Where the troop bars go that could not be read (``zoom_dump``).
BAR_SUBDIR = "battle"
MAX_PER_RUN = 20
QUIET_S = 60.0
SETTLE_S = 2.0

Saver = Callable[[Frame, Path, str], Path]


def _save(frame: Frame, directory: Path, label: str) -> Path:
    return save_png(frame, directory, label, datetime.now(UTC))


class UnknownDump:
    def __init__(
        self,
        directory: Path,
        *,
        max_per_run: int = MAX_PER_RUN,
        quiet_s: float = QUIET_S,
        settle_s: float = SETTLE_S,
        save: Saver = _save,
    ) -> None:
        if max_per_run < 0 or quiet_s < 0 or settle_s < 0:
            raise ValueError("max_per_run, quiet_s and settle_s must not be negative")
        self.directory = directory
        self.max_per_run = max_per_run
        self.quiet_s = quiet_s
        self.settle_s = settle_s
        self._save = save
        self.saved: list[Path] = []
        self._stretch_since: float | None = None
        self._stretch_saved = False
        self._last_saved_at: float | None = None
        self._last_digest: bytes | None = None

    def observe(self, frame: Frame, screen: Screen, now: float) -> Path | None:
        """Look at one classified frame; return the path of the file written, if any."""
        if screen not in DUMPED_SCREENS:
            self._stretch_since = None
            self._stretch_saved = False
            return None
        if self._stretch_since is None:
            self._stretch_since = now
        if (
            self._stretch_saved
            or len(self.saved) >= self.max_per_run
            or now - self._stretch_since < self.settle_s
            or (self._last_saved_at is not None and now - self._last_saved_at < self.quiet_s)
        ):
            return None
        digest = hashlib.sha256(frame.tobytes()).digest()
        if digest == self._last_digest:
            return None
        self._stretch_saved = True
        self._last_saved_at = now
        self._last_digest = digest
        try:
            path = self._save(frame, self.directory, f"unknown_{screen.value}")
        except (OSError, ValueError) as exc:
            log.warning("unknown_dump_failed error=%s", exc)
            return None
        self.saved.append(path)
        log.info("unknown_dump path=%s screen=%s", path, screen.value)
        return path


def unknown_dump_for(capture_dir: Path) -> UnknownDump:
    """The dump of a live run: ``<capture dir>/unknown`` with the default limits."""
    return UnknownDump(capture_dir / SUBDIR)
