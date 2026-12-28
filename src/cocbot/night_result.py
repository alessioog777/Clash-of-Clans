"""How one trip to the night village ended (``NightResult``, ``NightEnd``)."""

from dataclasses import dataclass, field
from enum import StrEnum


class NightStatus(StrEnum):
    # Something was collected, bought or fought, and the home village is back.
    DONE = "done"
    NOTHING = "nothing"
    # A dry-run device logged the first tap: nothing was sent.
    DRY = "dry_run"
    # The boat of the home village was not found: nothing was tapped.
    BOAT_NOT_FOUND = "boat_not_found"
    # What should be read or tapped was not certain; the home village is back.
    UNREADABLE = "unreadable"
    # The game found nobody to attack; the search was cancelled and the home village is back.
    NO_OPPONENT = "no_opponent"
    # A popup of the game came between; the supervisor deals with it.
    SKIPPED = "skipped"
    # -- these end the routine for the run --
    # A purchase could not be proven.
    UNVERIFIED = "unverified"
    # The way back to the home village was not found.
    STUCK = "stuck"
    # An input was refused by the tapper: a mistake of the routine.
    LOST = "lost"


STOPS = frozenset({NightStatus.UNVERIFIED, NightStatus.STUCK, NightStatus.LOST})


@dataclass(frozen=True)
class BattleSummary:
    """What the battles of one trip brought (the hook ``NightFlow.battles``)."""

    fought: int = 0
    stars: int = 0
    # The last searches found nobody: the next trip waits like after one that did not end well.
    no_opponent: bool = False


@dataclass
class NightResult:
    status: NightStatus = NightStatus.NOTHING
    reason: str = ""
    # "gold", "elixir", "gem", "cart", "boost".
    collected: list[str] = field(default_factory=list)
    # "cannon 6 for 1000000 gold", in the order they were started.
    upgrades: list[str] = field(default_factory=list)
    # What was wanted and why it was left.
    notes: list[str] = field(default_factory=list)
    battles: int = 0
    stars: int = 0
    taps: tuple[str, ...] = ()
    # Gold and elixir there on arrival ("start") and before the way home ("end"), as read.
    amounts: dict[str, dict[str, int]] = field(default_factory=dict, compare=False)

    @property
    def useful(self) -> bool:
        return bool(self.collected or self.upgrades or self.battles)

    @property
    def storages_full(self) -> bool:
        """Battles were won and still neither gold nor elixir is another than before: there is
        no room for loot, and nothing it could be spent on was found."""
        start, end = self.amounts.get("start", {}), self.amounts.get("end", {})
        return self.stars > 0 and len(start) == 2 and start == end


class NightEnd(Exception):
    """Ends the trip from inside a step (the way home is still taken)."""

    def __init__(self, status: NightStatus, reason: str = "") -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
