"""What one call of an upgrade routine ends with: its status and its result.

Kept out of ``upgrade.py`` (near its size limit) so the builder-menu routine can share
them; ``cocbot.upgrade`` re-exports every name.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class UpgradeStatus(StrEnum):
    DONE = "done"
    SKIPPED = "skipped"
    DRY_RUN = "dry_run"
    ABORTED = "aborted"
    STUCK = "stuck"
    UNVERIFIED = "unverified"
    NOT_HOME = "not_home"
    # The builder menu: its whole list offered nothing to buy now (or was not read to its
    # end); the wall path may still run.
    NOTHING_ELIGIBLE = "nothing_eligible"
    # The builder menu: after a confirm the game showed a screen never seen there; the
    # menu path stops for the run until a purchase was watched (``supervised``).
    STOP_SUPERVISED = "stop_supervised"


# Outcomes after which upgrading may go on (also the exit code 0 ones, with dry_run).
GOES_ON = frozenset({UpgradeStatus.DONE, UpgradeStatus.SKIPPED, UpgradeStatus.NOTHING_ELIGIBLE})


@dataclass(frozen=True)
class UpgradeResult:
    status: UpgradeStatus
    resource: str = "gold"
    price: int | None = None
    spent: int = 0
    wall: str | None = None
    reason: str = ""
    taps: tuple[str, ...] = ()


@dataclass(frozen=True)
class MenuResult:
    """One call of the builder-menu routine (``upgrade_menu_flow``). ``taps`` are its
    input kinds, each prefixed ``menu_`` (they never count as wall taps)."""

    status: UpgradeStatus
    item: str | None = None
    kind: str | None = None
    resource: str | None = None
    price: int | None = None
    spent: int = 0
    reason: str = ""
    taps: tuple[str, ...] = ()
    # The list was read to its proven end (None: it was not read).
    complete: bool | None = None
    # A choice was made and logged without buying (decide_only).
    decided: bool = False
    # Stop the menu path for the run (a town hall level that is not the configured one).
    disable: bool = False
    # The call sent nothing: the village was not on screen (``upgrade_run`` ends the tick).
    away: bool = False
    # An UpgradeError (a budget, a forbidden point) ended the call: the wall path stops
    # too (``upgrade_danger``).
    danger: bool = False
    # The cheapest price of each resource that was too expensive: the list is worth
    # reading again once a storage holds it.
    cheapest: Mapping[str, int] = field(default_factory=dict)
    # Aborted before any confirm, back home: the menu may be tried again later
    # (``upgrade_menu_run``); an UpgradeError (a budget, a forbidden point) never is.
    free_abort: bool = False
