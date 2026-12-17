"""The only path from the upgrade routine to ``device.tap``: ``UpgradeTapper``.

Nothing here takes a coordinate from its caller. The caller names a target: a wall point
of the layout by name, the gold upgrade button of the bar (found here, by template and
colour), the confirm of the dialog, the dialog's X, the deselect point. For each input the
tapper takes frame A and checks it, takes frame B right before the send and checks it
again, asks the limiter (one input per target every ``KEY_INTERVAL_S``) and the budget of
the call, checks the point against the forbidden rectangles of ``upgrade_layout``, and
only then sends. The confirm, the only input that pays, needs all seven dialog checks on
frames A and B (with the same price) and the cheap ones on a third frame C taken
immediately before the send; it is sent at most once per call and never retried.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.collect import CollectLayout, is_covered
from cocbot.device import Device, sends_input
from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Point
from cocbot.handlers import TapLimiter
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import (
    CONFIRM_AREA,
    CONFIRM_POINT,
    DIALOG_GEM_AREA,
    DIALOG_X_POINT,
    UpgradeLayout,
    check_point,
)
from cocbot.upgrade_vision import (
    GEM_LIMIT,
    BarButton,
    body_color,
    coin_ok,
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
    gem_anywhere,
    is_grass,
    selection,
    single_confirm,
    view_ok,
)
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

# Inputs of each kind one call may send, and of all kinds together. Code, not config.
BUDGETS: Mapping[str, int] = {
    "wall": 2,
    "upgrade_button": 1,
    "confirm": 1,
    "dialog_close": 1,
    "deselect": 2,
}
MAX_INPUTS = 7
# Minimum time between two inputs on the same target, in seconds.
KEY_INTERVAL_S = 2.0
# Frame B must find the bar button this close to where frame A found it.
BUTTON_TOLERANCE = 3
# Screens that are a window over the village or the dialog.
OVERLAYS = frozenset({Screen.DISCONNECTED, Screen.SYSTEM_DIALOG, Screen.POPUP})
# Why ``_send`` withheld an input that the limiter refused.
TOO_SOON = "too soon after the last input on it"
# What ``home`` expects to be selected: nothing, a wall, or any building (a wall too).
NOTHING, WALL, ANY = "nothing", "wall", "any"


@dataclass(frozen=True)
class TapRecord:
    kind: str
    target: str
    point: Point
    screen: Screen
    at: float


@dataclass(frozen=True)
class Outcome:
    sent: bool
    # Why nothing was sent ("" when it was).
    why: str = ""
    # Frame A allowed the input, frame B (or C) did not: the screen changed under it.
    withheld: bool = False
    # upgrade_button only: two looks at the plain bar of the selected wall agreed that it
    # has no eligible gold button (maximum level, red price): not a passing state.
    no_button: bool = False


class UpgradeTapper:
    """One instance per call of the routine; ``taps`` is everything it sent, in order."""

    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        layout: UpgradeLayout,
        collect: CollectLayout,
        clock: Callable[[], float],
        *,
        cost_cap: int,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._layout = layout
        self._collect = collect
        self._clock = clock
        self._cost_cap = cost_cap
        self._limiter = TapLimiter(KEY_INTERVAL_S)
        self._used: dict[str, int] = {}
        self.taps: list[TapRecord] = []
        # True once the confirm was sent: it is never sent again in this call.
        self.committed = False

    # -- looking ---------------------------------------------------------------------

    def shot(self) -> Frame:
        return self._device.screenshot()

    def screen(self, frame: Frame) -> Screen:
        return self._classifier.classify(frame).screen

    def home(self, frame: Frame, *, selected: str) -> str:
        """ "" when ``frame`` is the lit village at the default zoom with nothing over it
        and ``selected`` (NOTHING, WALL or ANY building) selected; else why not."""
        screen = self.screen(frame)
        if screen is not Screen.VILLAGE:
            return f"the screen is {screen.value}"
        if is_dimmed(frame) is not False:
            return "the frame is dimmed"
        if not view_ok(frame, self._layout.view_probe).ok:
            return "the view is not the default zoom"
        shown = selection(frame)
        if selected == NOTHING and shown:
            return "a wall is selected" if shown == WALL else "a building is selected"
        if selected == WALL and shown != WALL:
            return "no wall is selected"
        if selected == ANY and not shown:
            return "nothing is selected"
        if is_covered(frame, self._collect):
            return "something covers the village"
        return ""

    def dialog(self, frame: Frame, price: int, storage: int) -> str:
        """ "" when ``frame`` is the wall upgrade dialog, every check passes and it shows
        ``price``; else why not."""
        why = self._dialog_open(frame)
        if why:
            return why
        verdict = dialog_verdict(frame, "gold", cost_cap=self._cost_cap, storage=storage)
        if not verdict.ok:
            return f"dialog check {verdict.reason}"
        if verdict.price != price:
            return f"the price changed to {verdict.price}"
        return ""

    def _dialog_open(self, frame: Frame) -> str:
        """ "" when ``frame`` is the upgrade dialog with no window over it."""
        screen = self.screen(frame)
        if screen is not Screen.UPGRADE_DIALOG:
            return f"the screen is {screen.value}"
        if self._classifier.shows(frame, OVERLAYS):
            return "a window is over the dialog"
        return ""

    def _dialog_cheap(self, frame: Frame) -> str:
        """The last look before the confirm: a few milliseconds, no classification."""
        if not self._classifier.shows(frame, {Screen.UPGRADE_DIALOG}):
            return "the dialog is gone"
        if self._classifier.shows(frame, OVERLAYS):
            return "a window is over the dialog"
        if not coin_ok(frame):
            return "dialog check confirm_coin"
        if gem_anywhere(frame, DIALOG_GEM_AREA) >= GEM_LIMIT:
            return "dialog check gem"
        if not single_confirm(frame):
            return "dialog check blue_confirm"
        return ""

    # -- sending ---------------------------------------------------------------------

    def remaining(self, kind: str) -> int:
        return BUDGETS[kind] - self._used.get(kind, 0)

    def _send(self, kind: str, target: str, point: Point, screen: Screen) -> Outcome:
        if self._used.get(kind, 0) >= BUDGETS[kind]:
            raise UpgradeError(f"the budget of this call for {kind!r} ({BUDGETS[kind]}) is used up")
        if len(self.taps) >= MAX_INPUTS:
            raise UpgradeError(f"this call has sent its {MAX_INPUTS} inputs")
        now = self._clock()
        if not self._limiter.allow(f"{kind}:{target}", now):
            log.info(format_event("upgrade_tap_withheld", kind=kind, why=TOO_SOON))
            return Outcome(False, TOO_SOON, withheld=True)
        self._used[kind] = self._used.get(kind, 0) + 1
        self._device.tap(point)
        self.taps.append(TapRecord(kind, target, point, screen, now))
        event = "upgrade_tap" if sends_input(self._device) else "upgrade_would_tap"
        log.info(
            format_event(event, kind=kind, target=target, x=point.x, y=point.y, screen=screen.value)
        )
        return Outcome(True)

    @staticmethod
    def _withheld(kind: str, why: str) -> Outcome:
        log.info(format_event("upgrade_tap_withheld", kind=kind, why=why))
        return Outcome(False, f"frame B: {why}", withheld=True)

    # -- the targets -----------------------------------------------------------------

    def wall(self, name: str) -> Outcome:
        """Tap wall point ``name`` of the layout on the plain village."""
        point = check_point(f"wall {name}", self._layout.wall(name).point)
        why = self.home(self.shot(), selected=NOTHING)
        if why:
            return Outcome(False, why)
        why = self.home(self.shot(), selected=NOTHING)
        if why:
            return self._withheld("wall", why)
        return self._send("wall", name, point, Screen.VILLAGE)

    def _button(self, frame: Frame) -> tuple[BarButton | None, str, bool]:
        """The eligible button, or None, why not and whether the plain bar of the wall
        was seen without any eligible button."""
        why = self.home(frame, selected=WALL)
        if why:
            return None, why, False
        buttons = find_bar_buttons(frame)
        button, why = eligible_button(frame, buttons)
        return button, why, button is None and not any(b.eligible for b in buttons)

    def upgrade_button(self) -> Outcome:
        """Tap the one beige gold "Verbessern" button of the selected wall's bar."""
        first, why, none = self._button(self.shot())
        if first is None:
            # A second look tells a bar without a gold button from a passing frame.
            again = none and self._button(self.shot())[2]
            return Outcome(False, why, no_button=again)
        frame = self.shot()
        second, why, _ = self._button(frame)
        if second is None:
            return self._withheld("upgrade_button", why)
        if (
            abs(second.centre.x - first.centre.x) > BUTTON_TOLERANCE
            or abs(second.centre.y - first.centre.y) > BUTTON_TOLERANCE
        ):
            return self._withheld("upgrade_button", "the button moved")
        if body_color(frame, second.centre) != "beige":
            return self._withheld("upgrade_button", "the button is not beige")
        point = check_point("upgrade_button", second.centre)
        return self._send("upgrade_button", "gold", point, Screen.VILLAGE)

    def confirm(self, price: int, storage: int) -> Outcome:
        """Tap the green confirm of the wall dialog that asks ``price`` gold, at most once
        per call and only when ``price`` is at most ``storage`` and the cost cap."""
        if self.committed:
            raise UpgradeError("the confirm was sent already in this call: never twice")
        point = check_point("confirm", CONFIRM_POINT, dialog_open=True)
        if not (
            CONFIRM_AREA.x <= point.x < CONFIRM_AREA.x + CONFIRM_AREA.w
            and CONFIRM_AREA.y <= point.y < CONFIRM_AREA.y + CONFIRM_AREA.h
        ):
            raise UpgradeError("confirm: the point is outside the confirm area")
        why = self.dialog(self.shot(), price, storage)
        if why:
            return Outcome(False, why)
        why = self.dialog(self.shot(), price, storage)
        if why:
            return self._withheld("confirm", why)
        why = self._dialog_cheap(self.shot())
        if why:
            return self._withheld("confirm", why)
        outcome = self._send("confirm", "gold", point, Screen.UPGRADE_DIALOG)
        if outcome.sent:
            self.committed = True
        return outcome

    def dialog_close(self) -> Outcome:
        """Tap the red X of the upgrade dialog."""
        point = check_point("dialog_close", DIALOG_X_POINT, dialog_open=True)
        why = self._dialog_open(self.shot())
        if why:
            return Outcome(False, why)
        why = self._dialog_open(self.shot())
        if why:
            return self._withheld("dialog_close", why)
        return self._send("dialog_close", "x", point, Screen.UPGRADE_DIALOG)

    def _grass(self, frame: Frame, selected: str) -> str:
        why = self.home(frame, selected=selected)
        if why:
            return why
        verdict = is_grass(frame, self._layout.deselect)
        return "" if verdict.ok else verdict.reason

    def deselect(self, *, selected: str = WALL) -> Outcome:
        """Tap the grass point of the layout while a wall (``ANY``: any building) is
        selected."""
        point = check_point("deselect", self._layout.deselect)
        why = self._grass(self.shot(), selected)
        if why:
            return Outcome(False, why)
        why = self._grass(self.shot(), selected)
        if why:
            return self._withheld("deselect", why)
        return self._send("deselect", "grass", point, Screen.VILLAGE)
