"""The battles of the last days, folded from the bot's log and kept in a small file.

The log of the bot is rotated by size and may reach back only three or four days, so what the
statistics need is written down (``<logs>/window/history.json``) with the time up to which the
log was counted: nothing is counted twice, and nothing is made up for the time before.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from cocbot.app_events import RESOURCES, Note, activity, farm_wait, news
from cocbot.control_files import write_json
from cocbot.events import error_text, format_event
from cocbot.panel_log import LogEvent
from cocbot.panel_status import Status

log = logging.getLogger("cocbot.panel")

FILE = "history.json"
VERSION = 1
KEEP_DAYS = 8
# A bot that runs writes at least once a minute. A longer silence was a pause or a stop.
GAP_S = 150.0
SAVE_EVERY_S = 60.0
# What a file may say at most: anything else was not written by us.
MAX_DAY_S, MAX_STARS, MAX_LOOT = 90000.0, 6, 10**9
# A file from the future (the clock of the PC was wrong) would stop all counting.
MAX_AHEAD = timedelta(hours=1)
# So many lines of each group stay in the activity log.
MAX_NOTES = 80


@dataclass(frozen=True)
class Battle:
    at: datetime
    # At the Builder Base: up to six stars, and neither percent nor loot are read.
    night: bool = False
    # None: the result was not read.
    stars: int | None = None
    percent: int | None = None
    loot: dict[str, int] = field(default_factory=dict)


@dataclass
class LogLine:
    at: datetime
    note: Note
    order: int
    count: int = 1


class History:
    """``battles`` oldest first; ``active`` holds the seconds the bot ran, by date."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.battles: list[Battle] = []
        self.active: dict[str, float] = {}
        # From when on there is anything to count.
        self.first: datetime | None = None
        self._through: datetime | None = None
        self._saved_at: float | None = None
        self._changed = False
        if path is not None:
            self._load(path)

    def seen(self, at: datetime) -> None:
        """The bot wrote something at ``at``."""
        if self.first is None:
            self.first = at
        if self._through is None or at <= self._through:
            self._through = self._through or at
            return
        gap = (at - self._through).total_seconds()
        if gap <= GAP_S:
            day = at.date().isoformat()
            self.active[day] = self.active.get(day, 0.0) + gap
        self._through = at
        self._changed = True

    def add(self, battle: Battle) -> None:
        """Before ``seen`` of the same moment. A battle that is in the file is not added."""
        old = self._through is not None and battle.at < self._through
        if old or any(b.at == battle.at for b in self.battles[-3:]):
            return
        self.battles.append(battle)
        self._changed = True
        self._saved_at = None  # worth writing down at once

    def save(self, clock: float, *, now: bool = False) -> None:
        """Write the file when there is something new, not more often than once a minute."""
        if self._path is None or self._through is None or not self._changed:
            return
        if not now and self._saved_at is not None and clock - self._saved_at < SAVE_EVERY_S:
            return
        self._saved_at, self._changed = clock, False
        self._forget()
        data: dict[str, object] = {
            "version": VERSION,
            "first": None if self.first is None else self.first.isoformat(),
            "through": self._through.isoformat(),
            "active": {day: round(seconds) for day, seconds in self.active.items()},
            "battles": [
                [b.at.isoformat(), b.night, b.stars, b.percent, b.loot] for b in self.battles
            ],
        }
        try:
            write_json(self._path, data)
        except OSError as exc:
            log.warning(format_event("window_history_failed", error=error_text(exc)))

    def _forget(self) -> None:
        assert self._through is not None
        oldest = self._through - timedelta(days=KEEP_DAYS)
        self.battles = [battle for battle in self.battles if battle.at >= oldest]
        limit = oldest.date().isoformat()
        self.active = {day: s for day, s in self.active.items() if day >= limit}

    def _load(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["version"] != VERSION:
                return
            through, first = _time(data["through"]), _time(data["first"])
            if through > datetime.now() + MAX_AHEAD:
                raise ValueError("a time in the future")
            active = {day: s for day, s in data["active"].items() if 0 <= s <= MAX_DAY_S}
            battles = [
                Battle(_time(at), night is True, _number(stars, MAX_STARS), _number(percent, 100),
                       {k: _number(loot[k], MAX_LOOT) or 0 for k in RESOURCES if k in loot})
                for at, night, stars, percent, loot in data["battles"]
            ]  # fmt: skip
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            # The log is counted anew, as far as it reaches back.
            log.warning(format_event("window_history_unread", error=error_text(exc)))
            return
        self._through, self.first, self.active, self.battles = through, first, active, battles


def _number(value: object, most: int) -> int | None:
    return value if type(value) is int and 0 <= value <= most else None


def _time(text: str) -> datetime:
    """Raises ``ValueError``, also for a time with a zone: ours have none."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is not None:
        raise ValueError("a time with a zone")
    return at


class AppStatus(Status):
    """What the window knows: in English, with the battles and a longer activity log."""

    _activity = staticmethod(activity)
    _waits = staticmethod(farm_wait)

    def __init__(self, path: Path | None = None) -> None:
        super().__init__()
        self.history = History(path)
        self._groups: dict[str, list[LogLine]] = {}
        self._last: LogLine | None = None
        self._order = 0
        # How many builders there are: only some events say it.
        self._all_builders = 0

    def add(self, event: LogEvent) -> None:
        if self.history.first is None or event.at < self.history.first:
            self.history.first = event.at
        super().add(event)
        if event.name == "night_attack":
            self.history.add(Battle(event.at, True, event.number("stars")))
        self.history.seen(event.at)

    def _note_village(self, event: LogEvent) -> None:
        super()._note_village(event)
        free, _, total = (self.builders or "").partition(" von ")
        if total:
            self._all_builders = int(total)
        elif free and int(free) <= self._all_builders:
            self.builders = f"{free} von {self._all_builders}"

    def _note_attack(self, event: LogEvent) -> None:
        before = len(self.attacks)
        super()._note_attack(event)
        if len(self.attacks) > before:
            done = self.attacks[-1]
            self.history.add(Battle(event.at, False, done.stars, done.percent, done.loot))

    def _note_news(self, event: LogEvent) -> None:
        note = news(event)
        if note is None:
            return
        last = self._last
        if last is not None and last.note == note:
            last.at, last.count = event.at, last.count + 1
            return
        self._order += 1
        self._last = LogLine(event.at, note, self._order)
        group = self._groups.setdefault(note.group, [])
        group.append(self._last)
        del group[:-MAX_NOTES]

    @property
    def lines(self) -> list[LogLine]:
        """The activity log, newest first."""
        lines = [line for group in self._groups.values() for line in group]
        return sorted(lines, key=lambda line: line.order, reverse=True)
