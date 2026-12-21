"""When the bot last tapped "Use" on each potion, kept across runs.

Nothing in the game shows a running potion, so the rule "not while one is still running"
needs this log: a new ``cocbot run``, a stop of the watchdog, a crash or ``cocbot items``
must all know that a potion was used less than its time ago. The file
(``<logging dir>/items_used.json``, gitignored) holds wall-clock times; ``used_at`` turns
them into times of the caller's monotonic clock.

``record`` writes the file BEFORE the "Use" tap: a run that dies right after the tap still
knows of the potion. When the file cannot be written, "Use" is not tapped. A file that
cannot be read counts as "every potion was just used" (an hour without potions is cheaper
than a wasted one); a time in the future counts as now.
"""

import json
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.items")

FILE_NAME = "items_used.json"
POTIONS = (
    "power_potion",
    "hero_potion",
    "builder_potion",
    "research_potion",
    "resource_potion",
)


class PotionLog:
    def __init__(
        self,
        path: Path | None,
        *,
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """``path`` None keeps the log in memory only (tests)."""
        self._path = path
        self._wall = wall
        self._clock = clock
        self._at: dict[str, float] = self._load()

    def _load(self) -> dict[str, float]:
        if self._path is None or not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
            at = {str(k): float(v) for k, v in data.items() if k in POTIONS}
        except (OSError, ValueError, TypeError) as exc:
            log.warning(
                format_event("items_log_unreadable", path=str(self._path))
                + f" - {exc}; every potion counts as just used"
            )
            now = self._wall()
            return dict.fromkeys(POTIONS, now)
        now = self._wall()
        return {item: min(t, now) for item, t in at.items()}

    def used_at(self, now: float | None = None) -> dict[str, float]:
        """When each potion was used, on the monotonic clock whose time is ``now``."""
        mono = self._clock() if now is None else now
        wall = self._wall()
        return {item: mono - (wall - min(t, wall)) for item, t in self._at.items()}

    def record(self, item: str) -> None:
        """Note ``item`` as used now and write the file. ``OSError``: not written."""
        at = dict(self._at)
        at[item] = self._wall()
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(at, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self._path)
        self._at = at
        log.info(format_event("items_log", item=item))


def potion_log(logs_dir: Path) -> PotionLog:
    return PotionLog(logs_dir / FILE_NAME)
