"""How one call of the obstacle routine ended (``ObstacleResult``, ``ObstacleEnd``)."""

from dataclasses import dataclass, field
from enum import StrEnum


class ObstacleStatus(StrEnum):
    # At least one obstacle was removed and paid for exactly.
    REMOVED = "removed"
    # Nothing left that may be tapped (or everything found was passed over).
    NOTHING = "nothing"
    # ``dry_run``: bars were read, "Remove" was not tapped (or the device is a dry one).
    DRY_RUN = "dry_run"
    # The village was not plain, no builder was free or a storage unread: no input, or
    # only the deselect of something left selected.
    NOT_READY = "not_ready"
    # Zoomed out, but the view is not one the templates have a scale for.
    NO_VIEW = "no_view"
    # Something passing came between: a withheld tap, a popup, a zoom-out that was cut off.
    SKIPPED = "skipped"
    # Too many targets in a row that were not what they looked like.
    REJECTED = "rejected"
    # "Remove" was tapped and the bar stayed, nothing was paid.
    REFUSED = "refused"
    # -- these end the routine for the run --
    ABORTED = "aborted"
    # A screen the routine does not know: no input on it.
    STUCK = "stuck"
    # "Remove" was tapped and the payment is not proven.
    UNVERIFIED = "unverified"
    # The gem counter fell.
    DANGER = "danger"
    # Something may still be selected.
    NOT_HOME = "not_home"


STOPS = frozenset(
    {
        ObstacleStatus.ABORTED,
        ObstacleStatus.STUCK,
        ObstacleStatus.UNVERIFIED,
        ObstacleStatus.DANGER,
        ObstacleStatus.NOT_HOME,
    }
)
FINE = frozenset({ObstacleStatus.REMOVED, ObstacleStatus.NOTHING, ObstacleStatus.DRY_RUN})


@dataclass(frozen=True)
class Removed:
    kind: str
    title: str
    resource: str
    price: int


@dataclass
class ObstacleResult:
    status: ObstacleStatus = ObstacleStatus.NOTHING
    reason: str = ""
    removed: list[Removed] = field(default_factory=list)
    # ``dry_run``: what would have been removed.
    would: list[Removed] = field(default_factory=list)
    taps: list[str] = field(default_factory=list)

    def spent(self, resource: str) -> int:
        return sum(item.price for item in self.removed if item.resource == resource)


class ObstacleEnd(Exception):
    """Ends the call from inside a step."""

    def __init__(self, status: ObstacleStatus, reason: str = "") -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
