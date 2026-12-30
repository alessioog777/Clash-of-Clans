"""What the night routine remembers across runs (``<logging dir>/night.json``).

``max_battles_per_day`` counts the battles of the local calendar day, the clock tower is
boosted once in ``BOOST_EVERY_S``. A purchase, a boost and a battle are written BEFORE
their tap: when the file cannot be written, ``OSError`` keeps the tap back. A file that
cannot be read counts as "all battles of today were fought, the tower was just boosted".

Beside it ``night_battles.jsonl`` gets one line per battle, only to be read by people.
"""

import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

FILE_NAME = "night.json"
BATTLES_NAME = "night_battles.jsonl"
BOOST_EVERY_S = 22 * 3600.0
MAX_PURCHASES = 50
UNREADABLE = 10**6


@dataclass
class _Data:
    last_trip: float = 0.0
    last_boost: float = 0.0
    day: str = ""
    battles: int = 0
    # [time, what] of the last purchases, the newest last.
    purchases: list[list] = field(default_factory=list)
    # Battles since ``night.troops_every`` is in use.
    troop_battles: int = 0
    # The same for ``night.witches_every``.
    witch_battles: int = 0
    # The same for ``night.hero_hold_every``.
    hold_battles: int = 0


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


class NightLog:
    def __init__(self, path: Path | None, *, wall: Callable[[], float] = time.time) -> None:
        """``path`` None keeps everything in memory only (tests)."""
        self._path = path
        self._wall = wall
        self._data = self._load()
        self._record_failed = False
        # Battles written down by this process; unlike ``battles_today`` midnight changes nothing.
        self.battles_here = 0

    def _load(self) -> _Data:
        if self._path is None or not self._path.exists():
            return _Data()
        now = self._wall()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return _Data(
                last_trip=min(float(raw["last_trip"]), now),
                last_boost=min(float(raw["last_boost"]), now),
                day=str(raw["day"]),
                battles=int(raw["battles"]),
                purchases=[[float(at), str(what)] for at, what in raw["purchases"]],
                troop_battles=int(raw.get("troop_battles", 0)),
                witch_battles=int(raw.get("witch_battles", 0)),
                hold_battles=int(raw.get("hold_battles", 0)),
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning(
                format_event("night_log_unreadable", path=str(self._path))
                + f" - {exc}; no more battles today, no boost for 22 h"
            )
        return _Data(last_boost=now, day=_day(now), battles=UNREADABLE)

    def _write(self, data: _Data) -> None:
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(data)), encoding="utf-8")
            os.replace(tmp, self._path)
        self._data = data

    def _changed(self, **values: object) -> None:
        self._write(_Data(**{**asdict(self._data), **values}))

    @property
    def last_trip(self) -> float:
        return self._data.last_trip

    @property
    def purchases(self) -> tuple[str, ...]:
        return tuple(what for _, what in self._data.purchases)

    def battles_today(self) -> int:
        return self._data.battles if self._data.day == _day(self._wall()) else 0

    def boost_due(self) -> bool:
        return self._wall() - self._data.last_boost >= BOOST_EVERY_S

    def trip(self) -> None:
        self._changed(last_trip=self._wall())

    def boosted(self) -> None:
        self._changed(last_boost=self._wall())

    def battle(self) -> None:
        self._changed(day=_day(self._wall()), battles=self.battles_today() + 1)
        self.battles_here += 1

    def no_battle(self) -> None:
        """The last one written down did not come about: the game found no opponent."""
        self.battles_here = max(self.battles_here - 1, 0)
        self._changed(day=_day(self._wall()), battles=max(self.battles_today() - 1, 0))

    def troops_turn(self, every: int) -> bool:
        """Count one more battle; whether it is an ``every``-th one."""
        count = self._data.troop_battles + 1
        self._changed(troop_battles=count)
        return count % every == 0

    def witches_turn(self, every: int) -> bool:
        """The same for the wait before the witches, with a count of its own."""
        count = self._data.witch_battles + 1
        self._changed(witch_battles=count)
        return count % every == 0

    def hold_turn(self, every: int) -> bool:
        """The same for the wait of the hero's ability, with a count of its own."""
        count = self._data.hold_battles + 1
        self._changed(hold_battles=count)
        return count % every == 0

    def bought(self, what: str) -> None:
        purchases = [*self._data.purchases, [self._wall(), what]]
        self._changed(purchases=purchases[-MAX_PURCHASES:])

    def battle_record(self, line: Mapping[str, object]) -> None:
        """Append what a battle was like. Never raises: it must not end a trip."""
        if self._path is None:
            return
        path = self._path.with_name(BATTLES_NAME)
        try:
            at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self._wall()))
            text = json.dumps({"time": at, **line})
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as file:
                file.write(text + "\n")
        except (OSError, ValueError, TypeError) as exc:
            if not self._record_failed:
                log.warning(format_event("night_record_failed", path=str(path)) + f" - {exc}")
            self._record_failed = True


def night_log(logs_dir: Path) -> NightLog:
    return NightLog(logs_dir / FILE_NAME)
