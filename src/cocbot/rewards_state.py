"""When rewards were claimed, kept across runs (``<logging dir>/rewards.json``).

``max_per_day`` counts the claims of the last 24 hours, so it holds over a restart.
``record`` writes the file BEFORE the claiming tap; when it cannot be written, nothing is
claimed. A file that cannot be read counts as "the daily limit is reached" for 24 hours.
A time in the future counts as now.
"""

import json
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.rewards_config import DAY_S, MAX_PER_DAY
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.rewards")

FILE_NAME = "rewards.json"


class RewardLog:
    def __init__(self, path: Path | None, *, wall: Callable[[], float] = time.time) -> None:
        """``path`` None keeps everything in memory only (tests)."""
        self._path = path
        self._wall = wall
        self._claimed: list[tuple[str, float]] = self._load()

    def _load(self) -> list[tuple[str, float]]:
        if self._path is None or not self._path.exists():
            return []
        now = self._wall()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return [(str(kind), min(float(at), now)) for kind, at in data["claimed"]]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning(
                format_event("rewards_log_unreadable", path=str(self._path))
                + f" - {exc}; the daily limit counts as reached for 24 h"
            )
        full = [("unreadable", now)] * MAX_PER_DAY
        try:
            self._write(full)  # so that the 24 h end
        except OSError as exc:
            log.warning(format_event("rewards_log_unwritten", error=str(exc)))
        return full

    def _write(self, claimed: list[tuple[str, float]]) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"claimed": claimed}), encoding="utf-8")
        os.replace(tmp, self._path)

    def claimed_today(self) -> int:
        now = self._wall()
        return sum(1 for _, at in self._claimed if now - at < DAY_S)

    def record(self, kind: str) -> None:
        """Note a claim now and write the file. ``OSError``: not written, not noted."""
        now = self._wall()
        claimed = [(name, at) for name, at in self._claimed if now - at < DAY_S]
        claimed.append((kind, now))
        self._write(claimed)
        self._claimed = claimed


def reward_log(logs_dir: Path) -> RewardLog:
    return RewardLog(logs_dir / FILE_NAME)
