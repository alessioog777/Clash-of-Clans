"""What one call of an upgrade routine ends with: its status and its result.

Kept out of ``upgrade.py`` (near its size limit) so the builder-menu routine can share
them; ``cocbot.upgrade`` re-exports every name.
"""

from dataclasses import dataclass
from enum import StrEnum


class UpgradeStatus(StrEnum):
    DONE = "done"
    SKIPPED = "skipped"
    DRY_RUN = "dry_run"
    ABORTED = "aborted"
    STUCK = "stuck"
    UNVERIFIED = "unverified"
    NOT_HOME = "not_home"


# Outcomes after which upgrading may go on (also the exit code 0 ones, with dry_run).
GOES_ON = frozenset({UpgradeStatus.DONE, UpgradeStatus.SKIPPED})


@dataclass(frozen=True)
class UpgradeResult:
    status: UpgradeStatus
    resource: str = "gold"
    price: int | None = None
    spent: int = 0
    wall: str | None = None
    reason: str = ""
    taps: tuple[str, ...] = ()
