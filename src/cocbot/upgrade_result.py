"""What one call of an upgrade routine ends with: its status and its result.

Kept out of ``upgrade.py`` (near its size limit) so the builder-menu routine can share
them; ``cocbot.upgrade`` re-exports every name.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot.errors import SessionLocked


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
    # A selected wall showed no button of any configured resource (``Upgrader`` backs
    # off and stops after a few such calls in a row).
    no_button: bool = False
    # Selected walls found at the last level the town hall allows (by the bar's title or
    # the dialog): ``Upgrader`` backs off after a few in a row.
    maxed: int = 0
    # Skipped as a disconnect, system dialog or popup (``upgrade_tap.OVERLAYS``) came over
    # the game after wheel turns at most (live 22.12.): the supervisor deals with it, the
    # end check at the village is not made, upgrading goes on.
    overlay: bool = False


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
    # The free builders read after a verified purchase (None: nothing was paid or read).
    builders: int | None = None
    # Aborted before any confirm, back home: the menu may be tried again later
    # (``upgrade_menu_run``); an UpgradeError (a budget, a forbidden point) never is.
    free_abort: bool = False
    # Walls upgraded in this call (proven), and how many of them by a wall ring.
    walls: int = 0
    rings: int = 0
    # Walls of the whole rows whose "Okay" went out (proven or not; one tap, many walls).
    row_walls: int = 0
    # A free abort that a disconnect, system dialog or popup (``upgrade_tap.OVERLAYS``) over
    # the game ended before any commit or selection, still shown on the call's last look
    # (live 22.12.): backed off like one at home, no stop for the run, the village is not
    # checked after it (the supervisor deals with it).
    overlay: bool = False
    # The run refused dialogs and bought no building or hero since: a call that finds
    # nothing to buy then does not start the count of the aborts again.
    dialogs_failing: bool = False

    @property
    def wall_inputs(self) -> int:
        """Walls this call may have upgraded: every confirm and ring use that went out and
        every wall of a confirmed row (proven or not) of a call that bought walls."""
        if self.kind != "wall":
            return 0
        single = sum(1 for tap in self.taps if tap in ("menu_confirm", "menu_ring_use"))
        return single + self.row_walls


# The inputs after which something of the menu may be paid (a free placement pays nothing).
MENU_PAID = frozenset({"menu_confirm", "menu_ring_use", "menu_wall_row_okay"})


class MenuLocked(SessionLocked):
    """A builder-menu call that a locked Windows session ended: ``result`` is the call as
    it stood (its taps say whether the confirm went out before the lock)."""

    def __init__(self, message: str, result: MenuResult) -> None:
        super().__init__(message)
        self.result = result

    @property
    def confirmed(self) -> bool:
        """A confirm or a wall ring's use went out before the lock: something may be
        bought (a ring spends no resource, but its wall counts toward the wall limits)."""
        return bool(MENU_PAID & set(self.result.taps))


class MenuEnd(Exception):
    """How a step ends the menu call early (``MenuUpgrade.run`` catches it)."""

    def __init__(self, status: UpgradeStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
