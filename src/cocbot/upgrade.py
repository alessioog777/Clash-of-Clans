"""``cocbot upgrade``: spend a full gold or elixir storage on ONE wall upgrade per call.

The path is the one the read-only exploration saw end to end: tap a wall segment on the
map, tap the beige "Verbessern" button of its bar that pays with the chosen resource,
check the confirmation dialog, tap its green confirm, prove the payment by that
resource's counter, deselect the wall. First the village is zoomed out with the mouse
wheel, and it stays zoomed out afterwards.

Every input goes through ``UpgradeTapper``. The flow (see README.md):

Z   on the plain village: wheel -10, +1 (must move the view), -2 (must move it back to
    where -10 left it), -2 (must not move it): the village is zoomed out as far as the
    wheel takes it; a turn that did otherwise ends the call as aborted. A turn withheld
    (a popup, a dimmed frame) or a view that does not come to rest ends it as skipped.
    With --dry-run the four turns are logged and not checked.
S1  two looks at the village: lit, zoomed out (both view probes found at one scale),
    nothing selected or covering it, a free builder and the counters of the configured
    resources read equal on both; the fullest one that is full and at least the cost cap
    pays (``upgrade_storage``).
I1  wall(name)                      (with --dry-run: logged, and the call ends here)
S2  the bar: the wall banner and exactly one beige button of that resource (coin, drop)
    with a white price, no gem.
I2  upgrade_button(resource)
S3  the dialog: all checks of ``upgrade_vision.dialog_verdict`` for that resource (a
    failed one saves the dialog frame as ``upgrade_dialog_<reason>``).
I3  confirm(price, storage, resource)   (once, never retried)
S4  that counter drops by exactly the price (two equal reads) within ``verify_s``.
S5  dialog_close() when a dialog check failed or the dialog stayed.
S6  deselect() on checked grass.

An unknown screen anywhere gets no input: a capture is saved and the call ends as stuck.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from cocbot.attack_layout import view_moved, view_signature
from cocbot.collect import CollectLayout
from cocbot.device import Device, sends_input
from cocbot.farm_config import FarmConfig
from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_config import UpgradeConfig
from cocbot.upgrade_cursor import WallCursor
from cocbot.upgrade_layout import (
    BUILDER_STRIP,
    ZOOM_IN_NOTCHES,
    ZOOM_OUT_NOTCHES,
    ZOOM_TEST_NOTCHES,
    UpgradeLayout,
)
from cocbot.upgrade_storage import StorageChoice, choose_storage
from cocbot.upgrade_tap import ANY, KEY_INTERVAL_S, NOTHING, TOO_SOON, WALL, UpgradeTapper
from cocbot.upgrade_vision import dialog_verdict, hall_required, selection, wall_banner
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

# Pause between two looks that must agree, and between two looks while verifying.
LOOK_S = 0.5
# Wait before the one second look at the deselect grass when it was not plain.
GRASS_RETRY_S = 1.5
# The view is at rest when three looks this far apart show the same; it must come to
# rest within ZOOM_SETTLE_S after a wheel turn. ``view_moved`` between village frames at
# rest (snow, walking troops; 559 pairs of captures/*stage4_run*, *fz*): median 1.3,
# at most 2.9, below its threshold of 5.0.
REST_S = 0.5
ZOOM_SETTLE_S = 10.0
ZOOM_SEQUENCE = (ZOOM_OUT_NOTCHES, ZOOM_IN_NOTCHES, ZOOM_TEST_NOTCHES, ZOOM_TEST_NOTCHES)

# Reads the HUD counter of a resource ("gold", "elixir") on a frame; None: not readable.
StorageReader = Callable[[Frame, str], int | None]
# Saves a frame the routine did not expect (``label`` names the moment).
Capture = Callable[[Frame, str], None]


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


class _Stuck(Exception):
    """An unknown or unexpected screen: no more input in this call."""


class _NotZoomed(Exception):
    """A wheel turn did not do what it must: no more input in this call."""


class _Passing(Exception):
    """The zoom-out was interrupted by a passing state (no input was refused for a
    reason that would last): no more input in this call, upgrading may go on."""


class Upgrade:
    def __init__(
        self,
        cfg: UpgradeConfig,
        farm: FarmConfig,
        layout: UpgradeLayout,
        collect: CollectLayout,
        classifier: ScreenClassifier,
        device: Device,
        *,
        read_storage: StorageReader,
        cost_cap: int | None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        cursor: WallCursor | None = None,
        wall: str | None = None,
        capture: Capture | None = None,
        resource: str | None = None,
    ) -> None:
        self._cfg = cfg
        self._farm = farm
        self._layout = layout
        self._device = device
        self._read_storage = read_storage
        # The resources that may pay (``resource`` forces one), and the one chosen.
        self._resources = (resource,) if resource else tuple(cfg.resources)
        self._resource: str | None = None
        self._cost_cap = cost_cap
        self._sleep = sleep
        self._clock = clock
        self._capture = capture
        self.cursor = cursor or WallCursor(tuple(w.name for w in layout.walls))
        self._forced = None if wall is None else layout.wall(wall).name
        self.tapper = UpgradeTapper(
            device, classifier, layout, collect, clock, cost_cap=cost_cap or 0
        )
        self._price: int | None = None
        self._spent = 0
        self._wall: str | None = None

    # -- the call --------------------------------------------------------------------

    def run(self) -> UpgradeResult:
        if self._cfg.town_hall_level == 0 or self._cost_cap is None:
            return self._end(UpgradeStatus.SKIPPED, "town_hall_level unset")
        try:
            status, reason = self._flow()
        except _Stuck as exc:
            status, reason = UpgradeStatus.STUCK, str(exc)
        except _NotZoomed as exc:
            status, reason = UpgradeStatus.ABORTED, str(exc)
        except _Passing as exc:
            status, reason = UpgradeStatus.SKIPPED, str(exc)
        if status not in (UpgradeStatus.STUCK, UpgradeStatus.DRY_RUN):
            why = self._not_home()
            if why:
                status, reason = UpgradeStatus.NOT_HOME, f"{reason}; {why}" if reason else why
        return self._end(status, reason)

    def _end(self, status: UpgradeStatus, reason: str) -> UpgradeResult:
        taps = tuple(record.kind for record in self.tapper.taps)
        resource = self._resource or "-"
        result = UpgradeResult(status, resource, self._price, self._spent, self._wall, reason, taps)
        log.info(
            format_event(
                "upgrade_end",
                status=status.value,
                resource=resource,
                price=self._price if self._price is not None else "-",
                spent=self._spent,
                wall=self._wall or "-",
                taps=len(taps),
                reason=reason or "-",
            )
        )
        return result

    def _flow(self) -> tuple[UpgradeStatus, str]:
        # Everything but the view first: no wheel turn when no upgrade could start anyway.
        _, why = self._village_ready(view=False)
        if why:
            return UpgradeStatus.SKIPPED, why
        why = self._zoom_out()
        if why:
            return UpgradeStatus.SKIPPED, why
        choice, why = self._village_ready(view=True)
        if why:
            return UpgradeStatus.SKIPPED, why
        order = [self._forced] if self._forced else self.cursor.order()
        if not order:
            return UpgradeStatus.SKIPPED, "no wall point is left (no button or maxed)"
        last = "no wall point was tried"
        for name in order[: self.tapper.remaining("wall")]:
            self._wall = name
            outcome = self.tapper.wall(name)
            if not outcome.sent:
                return UpgradeStatus.SKIPPED, f"wall {name}: {outcome.why}"
            self.cursor.last = name
            if not sends_input(self._device):
                return UpgradeStatus.DRY_RUN, "dry run: the first tap was logged"
            self._sleep(self._cfg.after_tap_s)
            result = self._on_bar(name, choice)
            if result is not None:
                return result
            last = f"wall {name} showed no {choice.resource} button"
        return UpgradeStatus.SKIPPED, last

    # -- Z ---------------------------------------------------------------------------

    def _zoom_out(self) -> str:
        """Z. "" once the village is proven zoomed out; why not when the village was not
        plain (no input). ``_NotZoomed`` when a turn did not do what it must, ``_Passing``
        when a turn was withheld or the view did not come to rest."""
        frame = self.tapper.shot()
        why = self.tapper.home(frame, selected=NOTHING, view=False)
        if why:
            return why
        if not sends_input(self._device):
            # Nothing moves on a dry run: the turns are logged, the village is taken as is.
            for notches in ZOOM_SEQUENCE:
                self._turn(notches)
            return ""
        self._turn(ZOOM_OUT_NOTCHES)
        out = self._rest()
        closer = self._rest_after(ZOOM_IN_NOTCHES)
        if view_moved(out, closer) is not True:
            raise _NotZoomed("a turn of the mouse wheel (+1) did not move the view")
        back = self._rest_after(ZOOM_TEST_NOTCHES)
        if view_moved(closer, back) is not True or view_moved(out, back) is not False:
            raise _NotZoomed("the wheel did not bring the view back to where -10 left it")
        last = self._rest_after(ZOOM_TEST_NOTCHES)
        if view_moved(back, last) is not False:
            raise _NotZoomed("the village is not known to be zoomed out")
        log.info(format_event("upgrade_zoomed_out"))
        return ""

    def _turn(self, notches: int) -> None:
        outcome = self.tapper.zoom(notches)
        if outcome.why == TOO_SOON:
            # The same turn less than the limiter's interval ago: wait for it once.
            self._sleep(KEY_INTERVAL_S)
            outcome = self.tapper.zoom(notches)
        if not outcome.sent:
            # Nothing was sent: a popup or a dimmed frame between two turns is no failed
            # proof. The next call starts the whole zoom-out again.
            raise _Passing(f"wheel {notches:+d} withheld: {outcome.why}")

    def _rest_after(self, notches: int) -> np.ndarray | None:
        self._turn(notches)
        return self._rest()

    def _rest(self) -> np.ndarray | None:
        """The signature of the view once three looks in a row show the same village."""
        deadline = self._clock() + ZOOM_SETTLE_S
        views: list[np.ndarray | None] = []
        while True:
            self._sleep(REST_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is not Screen.VILLAGE:
                self._stuck(frame, f"while zooming the screen is {screen.value}")
            views.append(view_signature(frame, self._layout.size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                return views[-1]
            if self._clock() >= deadline:
                raise _Passing("the view did not come to rest after a wheel turn")

    # -- S1 --------------------------------------------------------------------------

    def _village_ready(self, *, view: bool) -> tuple[StorageChoice, str]:
        """(the resource that pays, "") when an upgrade may start, else (-, why not).
        ``view``: the village must also be zoomed out (and the decision is logged)."""
        first = self.tapper.shot()
        self._sleep(LOOK_S)
        second = self.tapper.shot()
        none = StorageChoice(None)
        reads: list[tuple[tuple[int, int] | None, dict[str, int | None]]] = []
        for frame in (first, second):
            screen = self.tapper.screen(frame)
            if screen is not Screen.VILLAGE:
                self._stuck(frame, f"the screen is {screen.value}, not the village")
            why = self.tapper.home(frame, selected=NOTHING, view=view)
            if why:
                return none, why
            values = {name: self._read_storage(frame, name) for name in self._resources}
            reads.append((read_fraction(frame, BUILDER_STRIP), values))
        (builders, values), (builders_b, values_b) = reads
        if builders is None or builders != builders_b:
            return none, "the builder counter was not read twice alike"
        if builders[0] < 1:
            return none, "no free builder"
        assert self._cost_cap is not None
        alike = {name: v if v == values_b[name] else None for name, v in values.items()}
        choice = choose_storage(alike, self._resources, self._farm, self._cost_cap)
        if choice.resource is None:
            return none, choice.why
        if not view:
            return choice, ""
        self._resource = choice.resource
        # The price is known only from the dialog; until then the cap bounds it.
        log.info(
            format_event(
                "upgrade_decision",
                target="wall",
                resource=choice.resource,
                **{choice.resource: choice.value},
                capacity=choice.capacity,
                cost_cap=self._cost_cap,
                builders=f"{builders[0]}/{builders[1]}",
            )
        )
        return choice, ""

    # -- S2 .. S6 --------------------------------------------------------------------

    def _on_bar(self, name: str, choice: StorageChoice) -> tuple[UpgradeStatus, str] | None:
        """After the wall tap. None: this point showed no button of any configured
        resource (it is dead for the run), try the next one."""
        frame = self.tapper.shot()
        screen = self.tapper.screen(frame)
        if screen is not Screen.VILLAGE:
            self._stuck(frame, f"after the wall tap the screen is {screen.value}")
        if not wall_banner(frame).ok:
            if not selection(frame):
                return self._missed(name, frame)
            self.cursor.dead.add(name)
            # Whatever the tap selected instead is deselected too (the end check sees it).
            self._deselect(ANY)
            return UpgradeStatus.ABORTED, f"wall {name}: the tap selected no wall"
        resource = choice.resource
        assert resource is not None
        others = tuple(other for other in self._resources if other != resource)
        outcome = self.tapper.upgrade_button(resource, others)
        if outcome.withheld:
            self._deselect()
            return UpgradeStatus.ABORTED, f"upgrade button withheld: {outcome.why}"
        if not outcome.sent and not outcome.no_button:
            # A passing state (a popup, the bar still sliding in): the point stays usable.
            self._deselect()
            return UpgradeStatus.SKIPPED, f"wall {name}: {outcome.why}"
        if not outcome.sent:
            log.info(
                format_event("upgrade_no_button", wall=name, resource=resource, why=outcome.why)
            )
            self._deselect()
            if outcome.other_button:
                # Another configured resource can still pay for this wall: keep the point.
                return UpgradeStatus.SKIPPED, f"wall {name} shows no {resource} button"
            self.cursor.dead.add(name)
            return None
        self._sleep(self._cfg.after_tap_s)
        return self._on_dialog(name, resource, choice.value)

    def _missed(self, name: str, frame: Frame) -> tuple[UpgradeStatus, str]:
        """The tap selected nothing (live 17.12.: w5, cause unknown): the run goes on, a
        second miss kills the point. A bar shown late is deselected and aborts as before."""
        if self._capture is not None:
            self._capture(frame, "upgrade_no_selection")
        sent = len(self.tapper.taps)
        self._deselect(ANY)
        if len(self.tapper.taps) > sent:
            self.cursor.dead.add(name)
            return UpgradeStatus.ABORTED, f"wall {name}: the tap selected no wall"
        dead = self.cursor.miss(name)
        log.warning(format_event("upgrade_wall_missed", wall=name, dead=dead))
        return UpgradeStatus.SKIPPED, f"wall {name}: the tap selected nothing"

    def _on_dialog(self, name: str, resource: str, storage: int) -> tuple[UpgradeStatus, str]:
        frame = self.tapper.shot()
        screen = self.tapper.screen(frame)
        if screen is Screen.VILLAGE:
            self._deselect()
            return UpgradeStatus.ABORTED, "the upgrade dialog did not open"
        if screen is not Screen.UPGRADE_DIALOG:
            self._stuck(frame, f"after the upgrade button the screen is {screen.value}")
        if hall_required(frame):
            # The wall is at the last level its town hall allows. The call's one upgrade
            # button is spent: close; the next call takes the next wall point.
            self.cursor.dead.add(name)
            log.info(format_event("upgrade_wall_maxed", wall=name))
            return self._close(UpgradeStatus.SKIPPED, f"wall {name} needs a higher town hall")
        assert self._cost_cap is not None
        verdict = dialog_verdict(frame, resource, cost_cap=self._cost_cap, storage=storage)
        self._price = verdict.price
        if not verdict.ok:
            # Kept for the templates still to cut (the elixir confirm icon).
            if self._capture is not None:
                self._capture(frame, f"upgrade_dialog_{verdict.reason}")
            return self._close(UpgradeStatus.ABORTED, f"dialog check {verdict.reason}")
        assert verdict.price is not None
        outcome = self.tapper.confirm(verdict.price, storage, resource)
        if not outcome.sent:
            return self._close(UpgradeStatus.ABORTED, f"confirm withheld: {outcome.why}")
        return self._verify(resource, storage, verdict.price)

    def _verify(self, resource: str, before: int, price: int) -> tuple[UpgradeStatus, str]:
        """S4: no input; the counter of ``resource`` must drop by exactly ``price``."""
        deadline = self._clock() + self._cfg.verify_s
        seen = "nothing"
        while self._clock() < deadline:
            self._sleep(LOOK_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is Screen.UPGRADE_DIALOG:
                seen = "the dialog stayed"
                continue
            if screen is not Screen.VILLAGE:
                self._stuck(frame, f"after the confirm the screen is {screen.value}")
            first = self._read_storage(frame, resource)
            self._sleep(LOOK_S)
            frame = self.tapper.shot()
            if self.tapper.screen(frame) is not Screen.VILLAGE:
                continue
            second = self._read_storage(frame, resource)
            if first is None or first != second:
                seen = f"the {resource} counter was not read twice alike"
                continue
            if before - first == price:
                self._spent = price
                log.info(
                    format_event(
                        "upgrade_paid", resource=resource, price=price, **{resource: first}
                    )
                )
                self._deselect()
                return UpgradeStatus.DONE, ""
            seen = f"{resource} dropped by {before - first}, not by the price {price}"
        if seen == "the dialog stayed":
            return self._close(UpgradeStatus.UNVERIFIED, seen)
        if wall_banner(self.tapper.shot()).ok:
            self._deselect()
        return UpgradeStatus.UNVERIFIED, seen

    def _close(self, status: UpgradeStatus, reason: str) -> tuple[UpgradeStatus, str]:
        """S5: the dialog's X, then deselect the wall behind it."""
        outcome = self.tapper.dialog_close()
        if outcome.sent:
            self._sleep(self._cfg.after_tap_s)
        frame = self.tapper.shot()
        screen = self.tapper.screen(frame)
        if screen is not Screen.VILLAGE:
            self._stuck(frame, f"{reason}; the dialog could not be closed ({screen.value})")
        self._deselect()
        return status, reason

    def _deselect(self, selected: str = WALL) -> None:
        """S6: tap the checked grass point; without grass on two looks: no tap."""
        outcome = self.tapper.deselect(selected=selected)
        # Passing states, waited for once: an earlier deselect of this call less than the
        # limiter's interval ago, or grass spoiled right after a dialog closed (live
        # 17.12.: snow or the fade-out, share 0.94).
        if outcome.why == TOO_SOON or "not plain grass" in outcome.why:
            self._sleep(KEY_INTERVAL_S if outcome.why == TOO_SOON else GRASS_RETRY_S)
            outcome = self.tapper.deselect(selected=selected)
        if not outcome.sent:
            log.warning(format_event("upgrade_deselect_skipped", why=outcome.why))
            return
        # Whether it worked is the end check's question (run: not_home otherwise).
        self._sleep(self._cfg.after_tap_s)

    def _not_home(self) -> str:
        frame = self.tapper.shot()
        screen = self.tapper.screen(frame)
        if screen is not Screen.VILLAGE:
            return f"the last screen is {screen.value}"
        shown = selection(frame)
        if shown:
            return "a wall is still selected" if shown == WALL else "a building is still selected"
        return ""

    def _stuck(self, frame: Frame, why: str) -> None:
        log.warning(format_event("upgrade_stuck", why=why))
        if self._capture is not None:
            self._capture(frame, "upgrade_stuck")
        raise _Stuck(why)
