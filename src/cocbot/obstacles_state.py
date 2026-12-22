"""What the obstacle routine remembers across runs (``<logging dir>/obstacles.json``).

* When an obstacle was removed: ``removed_today`` counts the last 24 hours, the limit
  ``max_per_day`` holds over a restart. ``record_removal`` writes the file BEFORE the
  "Remove" tap; when it cannot be written, nothing is removed.
* Which points turned out to be no obstacle the bot may remove, in coordinates of the
  reference view (they hold whatever the zoom), each for the time of its reason. A title
  the bot does not know says something about the kind, not the point: one look a day at
  one trunk is enough, until a title was cut for it (``titles``).

A file that cannot be read counts as "the daily limit is reached", for 24 hours. A time in
the future counts as now.
"""

import json
import logging
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cocbot.obstacles_config import MAX_PER_DAY
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.obstacles")

FILE_NAME = "obstacles.json"
DAY_S = 86400.0
SAME_PX = 8.0
# How long a point stays rejected. Reasons not listed are not remembered.
KEEP_S = {
    "not_obstacle": 7 * DAY_S,
    "gem": 30 * DAY_S,
    "no_bar": DAY_S,
    "other_buttons": DAY_S,
    "no_resource": DAY_S,
    "price_red": DAY_S,
    "price_unread": DAY_S,
    "other_title": DAY_S,
    "unstable": DAY_S,
    "unknown_title": DAY_S,
    # A dry run looked at it: the next dry call takes others. A live call ignores it.
    "dry_run": DAY_S,
}


@dataclass(frozen=True)
class Rejected:
    kind: str
    x: float
    y: float
    reason: str
    at: float
    # The titles known when the title was not (``unknown_title``).
    titles: list[str] = field(default_factory=list)


class ObstacleLog:
    def __init__(self, path: Path | None, *, wall: Callable[[], float] = time.time) -> None:
        """``path`` None keeps everything in memory only (tests)."""
        self._path = path
        self._wall = wall
        self._removed: list[float] = []
        self._rejected: list[Rejected] = []
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        now = self._wall()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            removed = [min(float(at), now) for at in data["removed"]]
            rejected = [
                Rejected(
                    str(entry["kind"]),
                    float(entry["x"]),
                    float(entry["y"]),
                    str(entry["reason"]),
                    min(float(entry["at"]), now),
                    [str(title) for title in entry["titles"]],
                )
                for entry in data["rejected"]
            ]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning(
                format_event("obstacles_log_unreadable", path=str(self._path))
                + f" - {exc}; the daily limit counts as reached for 24 h"
            )
            self._removed = [now] * MAX_PER_DAY
            try:
                self._write(self._removed, [])  # so that the 24 h end
            except OSError as failed:
                log.warning(format_event("obstacles_log_unwritten", error=str(failed)))
            return
        self._removed, self._rejected = removed, rejected

    def _write(self, removed: Sequence[float], rejected: Sequence[Rejected]) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        data = {"removed": list(removed), "rejected": [asdict(entry) for entry in rejected]}
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self._path)

    def removed_today(self) -> int:
        now = self._wall()
        return sum(1 for at in self._removed if now - at < DAY_S)

    def record_removal(self) -> None:
        """Note a removal now and write the file. ``OSError``: not written, not noted."""
        now = self._wall()
        removed = [at for at in self._removed if now - at < DAY_S] + [now]
        self._write(removed, self._rejected)
        self._removed = removed

    def reject(
        self, kind: str, at: tuple[float, float], reason: str, titles: Sequence[str] = ()
    ) -> None:
        """Remember the point ``at`` (of the reference view) when ``reason`` is one that
        lasts. A file that cannot be written costs a warning: this run still knows."""
        if reason not in KEEP_S:
            return
        now = self._wall()
        kept = [e for e in self._rejected if now - e.at < KEEP_S.get(e.reason, 0.0)]
        entry = Rejected(kind, round(at[0], 1), round(at[1], 1), reason, now, sorted(titles))
        self._rejected = [*kept, entry]
        try:
            self._write(self._removed, self._rejected)
        except OSError as exc:
            log.warning(format_event("obstacles_log_unwritten", error=str(exc)))

    def rejected(
        self, kind: str, at: tuple[float, float], titles: Sequence[str] = (), *, dry_run: bool
    ) -> str:
        """Why the obstacle of ``kind`` at ``at`` is left alone ("" when it is not).
        ``titles``: those known for ``kind`` now."""
        now = self._wall()
        for entry in self._rejected:
            if now - entry.at >= KEEP_S.get(entry.reason, 0.0):
                continue
            if entry.reason == "dry_run" and not dry_run:
                continue
            if entry.reason == "unknown_title":
                if entry.titles != sorted(titles):
                    continue
                if not titles and entry.kind == kind:
                    return entry.reason
            if abs(entry.x - at[0]) <= SAME_PX and abs(entry.y - at[1]) <= SAME_PX:
                return entry.reason
        return ""


def obstacle_log(logs_dir: Path) -> ObstacleLog:
    return ObstacleLog(logs_dir / FILE_NAME)
