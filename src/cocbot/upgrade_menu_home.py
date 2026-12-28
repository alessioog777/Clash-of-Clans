"""Back to the plain village after the builder menu: nothing selected, no blind tap.

``MenuHome.leave`` closes what the menu left open, each window by its own X through
``MenuTapper`` (a dialog, a "Supercharge" or "(Locked)" window, the menu, the town hall
popup, a placement), and waits on any other screen without input.

An entry tap of the menu moves the camera in and selects the building (s5x_17..19); after
the menu's X the village stays zoomed in with it selected, where the grass point of the
layout cannot be mapped (``view_fit`` needs the zoomed-out view). ``MenuHome.ensure``
therefore turns the wheel out (-10) with the building still selected, waits for the view
to come to rest and taps the grass point mapped onto the zoomed-out view, both through
``UpgradeTapper`` (its home checks, the grass on two looks, the budgets). Where the view
probes find no view (live 21.12.: the camera 93 pixels low, the event arrow over the
shore probe) it taps open grass found on the frame itself instead (``deselect_free``).
Either way the village must then show with nothing selected (the bar gone). When any step
is refused nothing else is sent and the reason is returned: the caller ends as not home,
unless a call that bought nothing then sees the plain village after all
(``home_after_all``, no input): a free abort, backed off, never a stop for the run.

``MenuFinish`` (mixed into ``MenuUpgrade``) ends a call that way. A disconnect, system
dialog or popup over the game (``upgrade_tap.OVERLAYS``) where the call would end stuck
or not home, with nothing committed (confirm, ring use, placement) and nothing selected
(no entry, wall bar, ring or ring confirm: no deselect would follow), ends it as a free
abort marked ``overlay`` instead, when the last look of M10 still shows the overlay (no
input after the look that saw it): the supervisor deals with it, the menu backs off,
nothing stops (live 22.12.: a disconnect while the wall path zoomed out stopped upgrading
for hours). A popup dismissed over the open menu leaves the menu behind: the stray
closer shuts it once a run, after that the watchdog (the menu still backs off).
"""

import logging
from collections.abc import Callable

import numpy as np

from cocbot.attack_layout import view_moved, view_signature
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Size
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_dialog_refused import refused_window
from cocbot.upgrade_layout import ZOOM_OUT_NOTCHES
from cocbot.upgrade_menu_listing import MenuListing
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_verify import (
    UNREAD,
    BuilderReader,
    Capture,
    HudReader,
    verify_payment,
)
from cocbot.upgrade_menu_vision import is_builder_menu
from cocbot.upgrade_menu_walls_run import MenuEnd
from cocbot.upgrade_result import MENU_PAID, UpgradeStatus
from cocbot.upgrade_tap import (
    ANY,
    COVERED,
    EITHER,
    KEY_INTERVAL_S,
    NOTHING,
    OVERLAYS,
    TOO_SOON,
    UpgradeTapper,
)
from cocbot.upgrade_view import NO_VIEW

log = logging.getLogger("cocbot.upgrade")

# Looks at the view while it comes to rest after the wheel, and how long it may take.
REST_S = 0.5
ZOOM_SETTLE_S = 10.0
# Wait before the second try at the grass when it was not plain.
GRASS_RETRY_S = 1.5
SELECTED = ("a building is selected", "a wall is selected")
# An aborted call that did not get home looks this long for the plain village.
LATE_HOME_S = 6.0
# How long the question for notifications may take to go once it was answered, and how long
# an unknown screen may be that window fading in.
ANSWER_S = 6.0
FADE_S = 1.0
# The inputs after which a call is no free abort (a payment, a ring, a placement).
COMMITS = MENU_PAID | {"menu_place_confirm"}
# The inputs that may leave a building or wall selected: no overlay abort after them.
SELECTS = frozenset(
    {
        "menu_entry", "menu_wall_bar", "menu_wall_ring", "menu_ring_confirm",
        "menu_wall_select_row", "menu_wall_row_buy", "menu_wall_row_cancel",
        "menu_wall_reselect",
    }
)  # fmt: skip


class MenuHome:
    def __init__(
        self,
        tapper: UpgradeTapper,
        size: Size,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        after_tap_s: float,
    ) -> None:
        self.tapper = tapper
        self._size = size
        self._sleep = sleep
        self._clock = clock
        self._after_tap_s = after_tap_s

    def leave(self, menu: MenuTapper, wait_s: float) -> str:
        """Close whatever the menu left open, each by its own X (``menu``'s budgets), then
        ``ensure``; why not when a screen stays for ``wait_s`` (unknown: no input)."""
        closers = {
            Screen.UPGRADE_DIALOG: ("dialog_x", menu.close_dialog),
            Screen.BUILDER_MENU: ("menu_x", menu.close_menu),
            Screen.TH_BLOCKED: ("th_x", menu.close_th_blocked),
            Screen.PLACEMENT: ("place_cancel", menu.cancel_placement),
            Screen.NOTIFICATION_POPUP: ("notice_no", menu.close_notice),
        }
        deadline = self._clock() + wait_s
        while True:
            frame = menu.shot()
            screen = menu.screen(frame)
            if screen is Screen.VILLAGE:
                why = self.ensure()
                if why and self.answered(menu):
                    self._sleep(KEY_INTERVAL_S)  # it came up on the way: once more
                    continue
                return why
            kind, close = closers.get(screen, ("", None))
            if screen is Screen.UNKNOWN and refused_window(frame):
                kind, close = "refused_x", menu.close_refused
            if close is not None and menu.remaining(kind) > 0:
                try:
                    sent = close().sent
                except UpgradeError as exc:
                    return f"the {screen.value} stays open: {' '.join(str(exc).split())}"
                if sent:
                    self._sleep(self._after_tap_s)
                    continue
            if self._clock() >= deadline:
                return f"the screen stayed {screen.value}"
            self._sleep(REST_S)

    def answered(self, menu: MenuTapper) -> bool:
        """Whether the question for notifications lay over the menu or the village and "Not
        now" took it away. A window that only fades in gets a moment; no other input."""
        sent, start = False, self._clock()
        while (waited := self._clock() - start) < ANSWER_S:
            frame = menu.shot()
            screen = menu.screen(frame)
            if screen is Screen.NOTIFICATION_POPUP:
                if menu.remaining("notice_no") > 0 and menu.close_notice().sent:
                    sent, start = True, self._clock()
            elif screen is Screen.BUILDER_MENU and is_builder_menu(frame):
                return sent
            elif screen not in (Screen.UNKNOWN, Screen.BUILDER_MENU):
                return sent
            elif not sent and waited >= FADE_S:
                return False
            self._sleep(REST_S)
        return False

    def swipe_opened(self, menu: MenuTapper) -> bool:
        """Whether an upgrade dialog lay over the list and its X took it away. A busy game takes
        a swipe for a tap on the row where it began (live 28.12.); nothing is confirmed. One X
        is kept for ``leave``."""
        if menu.remaining("dialog_x") <= 1 or not menu.close_dialog().sent:
            return False
        log.warning(format_event("menu_swipe_opened_dialog"))
        start = self._clock()
        while self._clock() - start < ANSWER_S:
            self._sleep(REST_S)
            frame = menu.shot()
            if menu.screen(frame) is Screen.BUILDER_MENU and is_builder_menu(frame):
                return True
        return False

    def plain(self) -> str:
        """ "" when the lit village shows with nothing selected; else why not."""
        return self.tapper.home(self.tapper.shot(), selected=NOTHING, view=False)

    def home_after_all(self, wait_s: float) -> bool:
        """Whether the plain village shows (nothing selected) on a look within ``wait_s``
        after ``leave`` failed; no input."""
        deadline = self._clock() + wait_s
        while True:
            self._sleep(REST_S)
            if not self.plain():
                return True
            if self._clock() >= deadline:
                return False

    def ensure(self) -> str:
        """ "" once the plain village shows with nothing selected; else why not (and what
        was refused)."""
        why = self.plain()
        zoomed_out = why == COVERED
        if zoomed_out:
            why = self._uncover()
        if why not in SELECTED:
            return why
        if not zoomed_out:
            # Dark rocks may read as a box here too (``_uncover``).
            outcome = self.tapper.zoom(ZOOM_OUT_NOTCHES, selected=ANY, covered=True)
            if not outcome.sent:
                return f"{why}; the zoom-out was withheld: {outcome.why}"
            why = self._rest()
            if why:
                return why
        outcome = self.tapper.deselect(selected=ANY)
        if outcome.why == TOO_SOON or "not plain grass" in outcome.why:
            self._sleep(KEY_INTERVAL_S if outcome.why == TOO_SOON else GRASS_RETRY_S)
            outcome = self.tapper.deselect(selected=ANY)
        if not outcome.sent and outcome.why.endswith(NO_VIEW):
            log.info(format_event("menu_deselect_free", why=outcome.why))
            outcome = self.tapper.deselect_free(selected=ANY)
        if not outcome.sent:
            log.warning(format_event("menu_deselect_skipped", why=outcome.why))
            return f"the selection stayed: the deselect was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        why = self.plain()
        return f"after the deselect: {why}" if why else ""

    def _uncover(self) -> str:
        """Turn the wheel out once and look again; ``plain`` after it. Live 23.12.: a page
        swipe moved the map behind the menu instead of the list, and the rocks beside the
        waterfall read as a box over the village. The wheel taps nothing."""
        outcome = self.tapper.zoom(ZOOM_OUT_NOTCHES, selected=EITHER, covered=True)
        if not outcome.sent:
            return COVERED
        log.info(format_event("menu_uncover"))
        return self._rest() or self.plain()

    def look_out(self) -> None:
        """The zoomed-out village, for another look at its counters; no tap."""
        if self.tapper.zoom(ZOOM_OUT_NOTCHES, selected=EITHER, covered=True).sent:
            self._rest()

    def _rest(self) -> str:
        """ "" once three looks in a row show the same village; else why not."""
        deadline = self._clock() + ZOOM_SETTLE_S
        views: list[np.ndarray | None] = []
        while True:
            self._sleep(REST_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is not Screen.VILLAGE:
                return f"while zooming out the screen is {screen.value}"
            views.append(view_signature(frame, self._size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                return ""
            if self._clock() >= deadline:
                return "the view did not come to rest after the zoom-out"


class MenuFinish:
    """M10 and the stuck end of a ``MenuUpgrade`` call (mixed into it: its tappers, home,
    capture, the menu's open and verify times, whether an UpgradeError ended it)."""

    tapper: MenuTapper
    home: MenuHome
    _listing: MenuListing | None
    _capture: Capture | None
    _open_s: float
    _verify_s: float
    _error: bool
    _overlay: bool
    _read_hud: HudReader
    _read_builders: BuilderReader
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _spent: int
    _builders: int | None
    _walls_bought: int
    # The payment whose counter was not readable, and its walls (``_late_proof``).
    _unread: tuple[dict, int] | None = None

    @property
    def listing(self) -> MenuListing | None:
        """The rows this call read (None: the menu was not read)."""
        return self._listing

    def _prove(self, *, walls: int, **payment) -> tuple[UpgradeStatus, str, int | None]:
        """``verify_payment`` of this call; a payment only unread is kept for home."""
        ended = verify_payment(
            self.tapper, self._read_hud, self._read_builders, self._sleep, self._clock,
            self._verify_s, self._capture, **payment,
        )  # fmt: skip
        if ended[0] is UpgradeStatus.UNVERIFIED and ended[1].endswith(UNREAD):
            self._unread = payment, walls
        return ended

    def _late_proof(self, reason: str) -> tuple[UpgradeStatus, str]:
        """At home: the same proof of the payment that was only unread, on the
        zoomed-out village. ``done`` when it holds exactly; else as it was."""
        assert self._unread is not None
        (payment, walls), self._unread = self._unread, None
        self.home.look_out()
        status, why, builders = self._prove(walls=walls, **payment)
        if status is not UpgradeStatus.DONE:
            return UpgradeStatus.UNVERIFIED, f"{reason}; at home: {why}"
        self._spent += payment["price"]
        self._builders = builders
        self._walls_bought += walls
        log.info(format_event("menu_paid_late", walls=walls))
        return status, ""

    def _finish(self, status: UpgradeStatus, reason: str) -> tuple[UpgradeStatus, str]:
        """M10: back to the plain village; not_home (or the worse status) when not."""
        why = self.home.leave(self.tapper, self._open_s + self._verify_s)
        if not why:
            if status is UpgradeStatus.UNVERIFIED and self._unread is not None:
                return self._late_proof(reason)
            return status, reason
        log.warning(format_event("menu_not_home", why=why))
        if self._capture is not None:
            self._capture(self.tapper.shot(), "menu_not_home")
        joined = f"{reason}; {why}" if reason else why
        if status is UpgradeStatus.ABORTED and self.home.home_after_all(LATE_HOME_S):
            log.info(format_event("menu_home_after_all"))
            return status, f"{joined}; home after all"
        if status in (UpgradeStatus.STOP_SUPERVISED, UpgradeStatus.UNVERIFIED):
            return status, joined
        screen = self.tapper.screen(self.tapper.shot())
        if self._passing(screen):
            # The verdict of the call (an overlay that turned unknown is not home).
            self._overlay = True
            return UpgradeStatus.ABORTED, f"{joined}; the screen is {screen.value} (passing)"
        return UpgradeStatus.NOT_HOME, joined

    def _stuck(self, frame: Frame, why: str) -> None:
        if self._passing(self.tapper.screen(frame)):
            # No input on it: M10 waits for the game to come back (no input while it stays)
            # and marks the call ``overlay`` only when its last look still shows one.
            log.warning(format_event("menu_overlay", why=why))
            raise MenuEnd(UpgradeStatus.ABORTED, why)
        log.warning(format_event("menu_stuck", why=why))
        if self._capture is not None:
            self._capture(frame, "menu_stuck")
        raise MenuEnd(UpgradeStatus.STUCK, why)

    def _passing(self, screen: Screen) -> bool:
        """Whether ``screen`` is an overlay that may end this call as a free abort: nothing
        committed or selected, no UpgradeError."""
        taps = {f"menu_{r.kind.removeprefix('menu_')}" for r in self.tapper.taps}
        return screen in OVERLAYS and not self._error and not (COMMITS | SELECTS) & taps
