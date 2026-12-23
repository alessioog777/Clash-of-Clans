"""How one call of the rewards routine ended (``RewardResult``, ``RewardEnd``, ``Refused``)."""

from dataclasses import dataclass, field
from enum import StrEnum


class RewardStatus(StrEnum):
    # At least one reward was claimed and seen to be gone.
    CLAIMED = "claimed"
    # Nothing waited, or nothing worth it (no room for the cart).
    NOTHING = "nothing"
    # ``dry_run``: something was seen and left (or the device is a dry one).
    DRY_RUN = "dry_run"
    # The plain village was not shown at the start: nothing was tapped.
    NOT_READY = "not_ready"
    # A popup of the game came between; the supervisor deals with it.
    SKIPPED = "skipped"
    # A screen was not what it should be; it was closed and the village is back.
    REFUSED = "refused"
    # -- these end the routine for the run --
    # The village did not come back.
    STUCK = "stuck"
    # The gem counter fell.
    DANGER = "danger"


STOPS = frozenset({RewardStatus.STUCK, RewardStatus.DANGER})
FINE = frozenset({RewardStatus.CLAIMED, RewardStatus.NOTHING, RewardStatus.DRY_RUN})


@dataclass
class RewardResult:
    status: RewardStatus = RewardStatus.NOTHING
    reason: str = ""
    # What was claimed, and with ``dry_run`` what would have been: "loot_cart",
    # "pass_card", "achievement".
    claimed: list[str] = field(default_factory=list)
    would: list[str] = field(default_factory=list)
    taps: list[str] = field(default_factory=list)


class RewardEnd(Exception):
    """Ends the whole call from inside a step."""

    def __init__(self, status: RewardStatus, reason: str = "") -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class Refused(Exception):
    """Ends one source; the village is shown again and the next source goes on."""
