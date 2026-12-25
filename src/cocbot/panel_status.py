"""What the panel knows about the bot, folded from the events of its log."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from cocbot.panel_log import LogEvent, parse_line
from cocbot.panel_text import RESOURCES, activity, farm_wait, news

MAX_NEWS = 12
_COUNTERS = (*RESOURCES, "gems")


@dataclass(frozen=True)
class Attack:
    at: datetime
    # None: the result screen was not read.
    stars: int | None = None
    loot: dict[str, int] = field(default_factory=dict)
    percent: int | None = None


@dataclass(frozen=True)
class Totals:
    attacks: int = 0
    stars: int = 0
    loot: dict[str, int] = field(default_factory=dict)


@dataclass
class News:
    at: datetime
    text: str
    count: int = 1


class Status:
    """Feed it every log line once, oldest first."""

    # The words for an event; the window has its own (``app_history``).
    _activity = staticmethod(activity)
    _waits = staticmethod(farm_wait)

    def __init__(self) -> None:
        self.activity: str | None = None
        self.activity_since: datetime | None = None
        self.resources: dict[str, int] = {}
        self.resources_at: datetime | None = None
        self.builders: str | None = None
        self.builders_at: datetime | None = None
        self.attacks: list[Attack] = []
        self.news: deque[News] = deque(maxlen=MAX_NEWS)
        self.started_at: datetime | None = None
        self.last_at: datetime | None = None
        self._farm_wait: str | None = None
        self._result: Attack | None = None

    def feed(self, lines: Iterable[str]) -> None:
        for line in lines:
            event = parse_line(line)
            if event is not None:
                self.add(event)

    def add(self, event: LogEvent) -> None:
        self.last_at = event.at
        if event.name == "start":
            self.started_at = event.at
            self._farm_wait = self._result = None
        self._note_activity(event)
        self._note_village(event)
        self._note_attack(event)
        self._note_news(event)

    def _note_news(self, event: LogEvent) -> None:
        text = news(event)
        if text is not None:
            last = self.news[-1] if self.news else None
            if last is not None and last.text == text:
                last.at, last.count = event.at, last.count + 1
            else:
                self.news.append(News(event.at, text))

    def _note_activity(self, event: LogEvent) -> None:
        if event.name == "farm_wait":
            self._farm_wait = self._waits(event) or self._farm_wait
        elif event.name == "farm_attack":
            self._farm_wait = None
        text = self._activity(event)
        if text is None:
            return
        if event.name.endswith("_wait"):
            # The farm says once why it waits; the waits of the others come and go.
            text = self._farm_wait or text
        if text != self.activity:
            self.activity, self.activity_since = text, event.at

    def _note_village(self, event: LogEvent) -> None:
        if event.name == "resources":
            found = {name: event.number(name) for name in _COUNTERS}
            known = {name: value for name, value in found.items() if value is not None}
            if known:
                self.resources.update(known)
                self.resources_at = event.at
        elif event.name in ("menu_paid", "upgrade_decision"):
            free, _, total = event.fields.get("builders", "").partition("/")
            if free.isdigit():
                self.builders = f"{free} von {total}" if total.isdigit() else free
                self.builders_at = event.at

    def _note_attack(self, event: LogEvent) -> None:
        if event.name == "attack_start":
            self._result = None
        elif event.name == "attack_result":
            loot = {name: event.number(name) or 0 for name in RESOURCES}
            self._result = Attack(event.at, event.number("stars"), loot, event.number("percent"))
        elif event.name == "attack_end" and event.fields.get("committed") == "True":
            self.attacks.append(self._result or Attack(event.at))
            self._result = None

    def totals(self, since: datetime) -> Totals:
        """The attacks that ended at ``since`` or later."""
        done = [attack for attack in self.attacks if attack.at >= since]
        loot = {name: sum(a.loot.get(name, 0) for a in done) for name in RESOURCES}
        return Totals(len(done), sum(a.stars or 0 for a in done), loot)
