"""The only path from the upgrade routine to ``device.tap``: ``UpgradeTapper``.

Nothing here takes a coordinate from its caller. The caller names a target: a wheel turn
over ``ZOOM_POINT`` by its notches, a wall point of the layout by name, the upgrade button
of the bar that pays with a resource (found here, by template and colour), the confirm of
the dialog, the dialog's X, the deselect point. Map points are measured on the reference
view and mapped onto the view both looks find (``upgrade_view.view_fit``; frames A and B
must map the point within ``VIEW_SAME_PX``), then checked again like a point of the layout
file. For each input the tapper takes frame A and checks it, takes frame B right before
the send and checks it again, asks the limiter (one input per target every
``KEY_INTERVAL_S``) and the budget of the call, checks the point against the forbidden
rectangles of ``upgrade_layout``, and only then sends. The confirm, the only input that
pays, needs all dialog checks for its resource on frames A and B (with the same price) and
the cheap ones (the confirm icon of that resource among them) on a third frame C taken
immediately before the send; it is sent at most once per call and never retried.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.collect import CollectLayout, is_covered
from cocbot.device import Device, sends_input
from cocbot.dialog_restart import DIALOG_SCREENS
from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, MapPoint, Point
from cocbot.handlers import TapLimiter
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_bar_price import bar_price
from cocbot.upgrade_free_grass import free_at, free_grass
from cocbot.upgrade_layout import (
    CONFIRM_AREA,
    CONFIRM_POINT,
    DIALOG_GEM_AREA,
    DIALOG_X_POINT,
    ZOOM_NOTCHES,
    ZOOM_POINT,
    UpgradeLayout,
    check_point,
    map_point_problem,
)
from cocbot.upgrade_view import NO_VIEW, ViewFit, is_grass, view_fit, view_kept
from cocbot.upgrade_vision import (
    GEM_LIMIT,
    BarButton,
    body_color,
    confirm_icon_ok,
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
    gem_anywhere,
    selection,
    single_confirm,
)
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

# Inputs of each kind one call may send, and of all kinds together. Code, not config.
BUDGETS: Mapping[str, int] = {
    "zoom": 4,
    "wall": 2,
    "upgrade_button": 1,
    "confirm": 1,
    "dialog_close": 1,
    "deselect": 2,
}
MAX_INPUTS = 11
# Minimum time between two inputs on the same target, in seconds.
KEY_INTERVAL_S = 2.0
# Frame B must find the bar button this close to where frame A found it.
BUTTON_TOLERANCE = 3
# Screens that are a window over the village or the dialog.
OVERLAYS = frozenset({*DIALOG_SCREENS, Screen.SYSTEM_DIALOG})
# Why ``_send`` withheld an input that the limiter refused.
TOO_SOON = "too soon after the last input on it"
COVERED = "something covers the village"
# What ``home`` expects to be selected: nothing, a wall, or any building (a wall too).
NOTHING, WALL, ANY = "nothing", "wall", "any"
# Whatever is selected or not (a building just placed shows no bar the vision knows).
EITHER = "either"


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
    # has no eligible button of the resource (maximum level, red price): not a passing
    # state.
    no_button: bool = False
    # upgrade_button only, with no_button: the bar shows an eligible button of another
    # resource the call may use (the wall can still be upgraded, with that one).
    other_button: bool = False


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
        self._fit: tuple[Frame, ViewFit] | None = None
        # The view of the last wall tap: selecting a wall does not move the camera.
        self._wall_view: ViewFit | None = None

    # -- looking ---------------------------------------------------------------------

    def shot(self) -> Frame:
        return self._device.screenshot()

    def screen(self, frame: Frame) -> Screen:
        return self._classifier.classify(frame).screen

    def view(self, frame: Frame) -> ViewFit:
        # The fit of the last frame is kept: one look asks for it more than once.
        if self._fit is None or self._fit[0] is not frame:
            self._fit = (frame, view_fit(frame, self._layout.view_probes))
        return self._fit[1]

    def _home_on_view(self, frame: Frame, selected: str) -> tuple[str, ViewFit]:
        """``home`` with the view, and the view found. While a wall of this call is
        selected, a view not found again (snow over a probe, live 19.12.) is the wall
        tap's view when both probes still stand where it found them (``view_kept``)."""
        why = self.home(frame, selected=selected, view=False)
        fit = self.view(frame)
        if why or fit.ok:
            return why, fit
        kept = self._wall_view
        if kept is not None and view_kept(frame, self._layout.view_probes, kept):
            log.info(format_event("upgrade_view_kept", scale=kept.scale))
            return "", kept
        return fit.reason, fit

    def home(self, frame: Frame, *, selected: str, view: bool = True) -> str:
        """ "" when ``frame`` is the lit village (with ``view``: the zoomed-out village the
        view probes find) with nothing over it and ``selected`` (NOTHING, WALL or ANY
        building, EITHER: no matter) selected; else why not."""
        screen = self.screen(frame)
        if screen is not Screen.VILLAGE:
            return f"the screen is {screen.value}"
        if is_dimmed(frame) is not False:
            return "the frame is dimmed"
        if view and not self.view(frame).ok:
            return NO_VIEW
        shown = selection(frame)
        if selected == NOTHING and shown:
            return "a wall is selected" if shown == WALL else "a building is selected"
        if selected == WALL and shown != WALL:
            return "no wall is selected"
        if selected == ANY and not shown:
            return "nothing is selected"
        if is_covered(frame, self._collect):
            return COVERED
        return ""

    def dialog(self, frame: Frame, price: int, storage: int, resource: str) -> str:
        """ "" when ``frame`` is the wall upgrade dialog paid with ``resource``, every
        check passes and it shows ``price``; else why not."""
        why = self._dialog_open(frame)
        if why:
            return why
        verdict = dialog_verdict(frame, resource, cost_cap=self._cost_cap, storage=storage)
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

    def _dialog_cheap(self, frame: Frame, resource: str) -> str:
        """The last look before the confirm: a few milliseconds, no classification."""
        if not self._classifier.shows(frame, {Screen.UPGRADE_DIALOG}):
            return "the dialog is gone"
        if self._classifier.shows(frame, OVERLAYS):
            return "a window is over the dialog"
        if not confirm_icon_ok(frame, resource):
            return "dialog check confirm_icon"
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
        if kind in ("zoom", "wall", "deselect"):
            point = MapPoint.of(point)
        if kind == "zoom":
            self._device.wheel(point, int(target))
        else:
            self._device.tap(point)
        self.taps.append(TapRecord(kind, target, point, screen, now))
        verb = "wheel" if kind == "zoom" else "tap"
        event = f"upgrade_{verb}" if sends_input(self._device) else f"upgrade_would_{verb}"
        log.info(
            format_event(event, kind=kind, target=target, x=point.x, y=point.y, screen=screen.value)
        )
        return Outcome(True)

    @staticmethod
    def _withheld(kind: str, why: str) -> Outcome:
        log.info(format_event("upgrade_tap_withheld", kind=kind, why=why))
        return Outcome(False, f"frame B: {why}", withheld=True)

    # -- the targets -----------------------------------------------------------------

    def zoom(self, notches: int, *, selected: str = NOTHING, covered: bool = False) -> Outcome:
        """Turn the wheel by ``notches`` over the plain village (any zoom) with
        ``selected`` selected (the builder menu leaves its building selected). With
        ``covered`` also when a patch looks like a box over the village (COVERED)."""
        if notches not in ZOOM_NOTCHES:
            raise UpgradeError(f"zoom: {notches} notches is not a turn of the zoom-out")
        point = check_point("zoom", ZOOM_POINT)
        passes = ("", COVERED) if covered else ("",)
        why = self.home(self.shot(), selected=selected, view=False)
        if why not in passes:
            return Outcome(False, why)
        why = self.home(self.shot(), selected=selected, view=False)
        if why not in passes:
            return self._withheld("zoom", why)
        return self._send("zoom", f"{notches:+d}", point, Screen.VILLAGE)

    def _mapped(self, name: str, point: Point, fits: tuple[ViewFit, ViewFit]) -> tuple[Point, str]:
        """``point`` of the reference view on the view both looks found, or why not."""
        first, second = fits
        if not first.same_view(second, point):
            return point, "the view moved between the two looks"
        mapped = second.map(point)
        problem = map_point_problem(mapped, self._collect.safe_region, self._collect.exclusions)
        if problem:
            return mapped, f"{name} on this view: {problem}"
        return check_point(name, mapped), ""

    def _look(self, selected: str) -> tuple[Frame, str, ViewFit]:
        frame = self.shot()
        return frame, self.home(frame, selected=selected), self.view(frame)

    def wall(self, name: str) -> Outcome:
        """Tap wall point ``name`` of the layout, mapped onto the view, on the plain village."""
        reference = check_point(f"wall {name}", self._layout.wall(name).point)
        _, why, first = self._look(NOTHING)
        if why:
            return Outcome(False, why)
        _, why, second = self._look(NOTHING)
        if why:
            return self._withheld("wall", why)
        point, why = self._mapped(f"wall {name}", reference, (first, second))
        if why:
            return self._withheld("wall", why)
        outcome = self._send("wall", name, point, Screen.VILLAGE)
        if outcome.sent:
            self._wall_view = second
        return outcome

    def _button(
        self, frame: Frame, resource: str, others: tuple[str, ...]
    ) -> tuple[BarButton | None, str, bool, bool]:
        """The eligible button of ``resource``, or None, why not, whether the plain bar of
        the wall was seen without any eligible button of it, and whether it showed one of
        ``others``."""
        why, _ = self._home_on_view(frame, WALL)
        if why:
            return None, why, False, False
        buttons = find_bar_buttons(frame)
        button, why = eligible_button(frame, resource, buttons)
        if button is not None and not self._affordable(frame, button):
            price = bar_price(frame, button.centre)
            button, why = None, f"the bar price {price} is over the cost cap {self._cost_cap}"
        none = button is None and not any(
            b.eligible_for(resource) and self._affordable(frame, b) for b in buttons
        )
        other = any(
            b.eligible_for(name) and self._affordable(frame, b) for b in buttons for name in others
        )
        return button, why, none, other

    def _affordable(self, frame: Frame, button: BarButton) -> bool:
        """The bar's price of ``button`` is not read over the cost cap (an unread price
        is left to the dialog's checks)."""
        price = bar_price(frame, button.centre)
        return price is None or price <= self._cost_cap

    def upgrade_button(self, resource: str, others: tuple[str, ...] = ()) -> Outcome:
        """Tap the one beige "Upgrade" button that pays with ``resource`` (gold: the
        coin, elixir: the drop) of the selected wall's bar. ``others``: the resources
        whose buttons tell a wall that can still be upgraded (``Outcome.other_button``)."""
        first, why, none, _ = self._button(self.shot(), resource, others)
        if first is None:
            if not none:
                return Outcome(False, why)
            # A second look tells a bar without the button from a passing frame.
            _, _, again, other = self._button(self.shot(), resource, others)
            return Outcome(False, why, no_button=again, other_button=again and other)
        frame = self.shot()
        second, why, _, _ = self._button(frame, resource, others)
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
        price = bar_price(frame, second.centre)
        log.info(format_event("upgrade_bar_button", resource=resource, price=price or "-"))
        return self._send("upgrade_button", resource, point, Screen.VILLAGE)

    def confirm(self, price: int, storage: int, resource: str) -> Outcome:
        """Tap the green confirm of the wall dialog that asks ``price`` of ``resource``,
        at most once per call and only when ``price`` is at most ``storage`` (of that
        resource) and the cost cap."""
        if self.committed:
            raise UpgradeError("the confirm was sent already in this call: never twice")
        point = check_point("confirm", CONFIRM_POINT, dialog_open=True)
        if not (
            CONFIRM_AREA.x <= point.x < CONFIRM_AREA.x + CONFIRM_AREA.w
            and CONFIRM_AREA.y <= point.y < CONFIRM_AREA.y + CONFIRM_AREA.h
        ):
            raise UpgradeError("confirm: the point is outside the confirm area")
        why = self.dialog(self.shot(), price, storage, resource)
        if why:
            return Outcome(False, why)
        why = self.dialog(self.shot(), price, storage, resource)
        if why:
            return self._withheld("confirm", why)
        why = self._dialog_cheap(self.shot(), resource)
        if why:
            return self._withheld("confirm", why)
        outcome = self._send("confirm", resource, point, Screen.UPGRADE_DIALOG)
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

    def _deselect_look(self, selected: str) -> tuple[Frame, str, ViewFit]:
        frame = self.shot()
        why, fit = self._home_on_view(frame, selected)
        return frame, why, fit

    def deselect(self, *, selected: str = WALL) -> Outcome:
        """Tap the grass point of the layout, mapped onto the view, while a wall (``ANY``:
        any building) is selected; the mapped point must show grass on both looks."""
        reference = check_point("deselect", self._layout.deselect)
        frame, why, first = self._deselect_look(selected)
        if not why:
            grass = is_grass(frame, first.map(reference))
            why = "" if grass.ok else grass.reason
        if why:
            return Outcome(False, why)
        frame, why, second = self._deselect_look(selected)
        point = reference
        if not why:
            point, why = self._mapped("deselect", reference, (first, second))
        if not why:
            grass = is_grass(frame, point)
            why = "" if grass.ok else grass.reason
        if why:
            return self._withheld("deselect", why)
        return self._send("deselect", "grass", point, Screen.VILLAGE)

    def deselect_free(self, *, selected: str = ANY) -> Outcome:
        """Tap open grass found on the frame itself (``upgrade_free_grass``) while
        ``selected`` is selected on the plain village whose view the probes do not find;
        the spot found on the first look must still be open grass on the second."""
        frame = self.shot()
        why = self.home(frame, selected=selected, view=False)
        spot = None
        if not why:
            spot = free_grass(frame, self._collect.safe_region, self._collect.exclusions)
            why = "" if spot is not None else "no open grass on the view"
        if why or spot is None:
            return Outcome(False, why)
        frame = self.shot()
        why = self.home(frame, selected=selected, view=False)
        if not why and not free_at(frame, spot):
            why = f"({spot.x}, {spot.y}) is no longer open grass"
        if why:
            return self._withheld("deselect", why)
        return self._send("deselect", "free_grass", spot, Screen.VILLAGE)
