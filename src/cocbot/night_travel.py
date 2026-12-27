"""From the home village to the night village and back, by boat; and the view of its map.

The boat at home is found by its hull and by the badge above it (15. to 23.12.2026: the
hull 0.79 and more on 199 of 251 captures of the village, 0.61 at most on the others, which
do not show the boat). ``go`` and ``back`` prove the other village on two looks in a row.
``back`` closes whatever is open first; it never ends a battle, it waits for its end.
"""

import logging
from collections.abc import Callable, Mapping
from functools import cache

import cv2
import numpy as np

from cocbot.errors import InputError
from cocbot.geometry import Frame, Point, Region
from cocbot.night_hand import Finder, NightHand
from cocbot.night_layout import OPEN_VIEW, RETURN_HOME, X_MENU
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_tap import PAN_MIN, allowed
from cocbot.night_view import NightView, find_boat, night_view, outpost_shown
from cocbot.night_vision import (
    army_window,
    boost_close,
    cart_window,
    result_screen,
    search_page,
    star_bonus_okay,
    start_window,
    template,
    troop_window,
    units_window,
    upgrade_window,
)
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_tap import OVERLAYS

log = logging.getLogger("cocbot.night")

MapFinder = Callable[[Frame, NightView], Point | None]

# --- the boat at home --------------------------------------------------------------------
# From the buttons on the left: a map pushed to the left has the boat at x=206 (27.12.2026).
HOME_AREA = Region(110, 440, 310, 235)
HOME_SCALES = (1.0, 0.975, 0.95, 0.925, 1.025, 1.05)
HULL_SCORE = 0.7
BADGE_SCORE = 0.72
# The badge stands this far from the middle of the hull (measured (10, -47) at every scale).
BADGE_OFF = (10, -47)
BADGE_PX = 8

# So far, and at most so often, the map is dragged up to free the boat of the bar below.
SHORE_PAN, SHORE_PANS = -60, 2

SAIL_S = 30.0
SECOND_TAP_S = 8.0
REST_S = 1.2
MAX_MOVES = 8
# Drags towards the wanted view, per call: one is enough unless the game stops it at an edge.
MAX_PANS = 4
WHEEL_OUT = -6
# An unknown screen may be a passing one (the fade between the villages).
PASS_S = 20.0
CLOSE_S = 5.0
# A battle is never ended early: both stages take at most this long.
BATTLE_S = 540.0
MAX_STEPS = 14
MAX_SAME = 2

NIGHT_ARRIVAL = (Screen.NIGHT_VILLAGE, Screen.NIGHT_STAR_BONUS)
BATTLES = (Screen.NIGHT_SCOUT, Screen.NIGHT_BATTLE)


@cache
def _home_part(name: str, scale: float) -> Frame:
    image = template(name).image
    if scale == 1.0:
        return image
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=method)


def _match(frame: Frame, name: str, scale: float, area: Region) -> tuple[float, Point]:
    image = _home_part(name, scale)
    height, width = image.shape[:2]
    result = cv2.matchTemplate(area.crop(frame), image, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    return float(score), Point(area.x + x + width // 2, area.y + y + height // 2)


def home_boat(frame: Frame) -> Point | None:
    """The badge of the boat in the home village, right above its hull. The hull is not
    tapped: the button of the season pass answers up to there (live 24.12., (238, 645))."""
    best = max(
        (_match(frame, "home_hull", scale, HOME_AREA) for scale in HOME_SCALES),
        key=lambda hit: hit[0],
    )
    score, hull = best
    if score < HULL_SCORE:
        return None
    left = hull.x + BADGE_OFF[0] - 27 // 2 - BADGE_PX
    top = hull.y + BADGE_OFF[1] - 26 // 2 - BADGE_PX
    area = Region(left, top, 27 + 2 * BADGE_PX, 26 + 2 * BADGE_PX)
    score, badge = max(
        (_match(frame, "home_badge", scale, area) for scale in HOME_SCALES),
        key=lambda hit: hit[0],
    )
    if score < BADGE_SCORE:
        return None
    return badge if allowed("boat_home", badge) else None


# --- closing what is open ------------------------------------------------------------------
def _panel_x(_: Frame) -> Point:
    # ``_close`` asks only while the classifier sees the panel: its X is one of the anchors.
    return X_MENU


def _cart_x(frame: Frame) -> Point | None:
    seen = cart_window(frame)
    return None if seen is None else seen.close


def _return_home(frame: Frame) -> Point | None:
    return RETURN_HOME if result_screen(frame) is not None else None


CLOSERS: Mapping[Screen, tuple[str, Finder]] = {
    Screen.NIGHT_CART: ("x_cart", _cart_x),
    Screen.NIGHT_MENU: ("x_menu", _panel_x),
    Screen.NIGHT_UPGRADE_DIALOG: ("x_dialog", upgrade_window),
    Screen.NIGHT_TROOP_DIALOG: ("x_troop", troop_window),
    Screen.NIGHT_UPGRADE_UNITS: ("x_troop", units_window),
    Screen.NIGHT_BOOST_DIALOG: ("x_boost", boost_close),
    Screen.NIGHT_START_ATTACK: ("x_start", start_window),
    Screen.NIGHT_ARMY: ("x_army", army_window),
    Screen.NIGHT_SEARCH: ("search_cancel", search_page),
    Screen.NIGHT_STAR_BONUS: ("bonus_okay", star_bonus_okay),
    Screen.NIGHT_RESULT: ("return_home", _return_home),
}


def _way(view: NightView) -> tuple[int, int]:
    """The drag that leads from ``view`` to ``OPEN_VIEW``; from there to the reference view
    (what is searched is not seen in the one, so it is tried in the other)."""
    dx, dy = round(OPEN_VIEW[0] - view.dx), round(OPEN_VIEW[1] - view.dy)
    if max(abs(dx), abs(dy)) >= PAN_MIN:
        return dx, dy
    return -round(view.dx), -round(view.dy)


class NightTravel:
    """``home_problem``: "" when the frame is the plain home village, else why not.
    ``zoom_out``: brings the home village to the view that shows the boat."""

    def __init__(
        self,
        hand: NightHand,
        home_problem: Callable[[Frame], str],
        zoom_out: Callable[[], str],
    ) -> None:
        self.hand = hand
        self._home_problem = home_problem
        self._zoom_out = zoom_out

    # -- there -------------------------------------------------------------------------
    def look_home(self) -> Point | None:
        """The boat in the plain home village as it stands; no input."""
        return self.hand.aim(self._home_boat)

    def _home_boat(self, frame: Frame) -> Point | None:
        """The boat, only while this very frame is the plain, lit home village: a window
        dims the village and leaves the boat's shape as it was."""
        boat = home_boat(frame)
        return None if boat is None or self._home_problem(frame) else boat

    def _find_home_boat(self) -> bool:
        """The boat in the view after zooming out, or after the map was dragged up a little:
        in the village of a town hall 19 the bar of events lay over its hull (26.12.2026)."""
        for _ in range(SHORE_PANS):
            if self.look_home() is not None:
                return True
            if self._home_problem(self.hand.frame()):
                return False  # a window came up: nothing is dragged over it
            self.hand.tapper.pan(0, SHORE_PAN)
        return self.look_home() is not None

    def go(self) -> None:
        """Sail to the night village. ``NightEnd`` when that did not work out."""
        hand = self.hand
        frame = hand.frame()
        if hand.screen(frame) in NIGHT_ARRIVAL:
            return
        why = self._home_problem(frame)
        if why:
            if hand.screen(frame) in OVERLAYS:
                raise NightEnd(NightStatus.SKIPPED, why)
            raise NightEnd(NightStatus.UNREADABLE, f"the plain home village is not shown: {why}")
        if self.look_home() is None:
            why = self._zoom_out()
            if why or not self._find_home_boat():
                raise NightEnd(NightStatus.BOAT_NOT_FOUND, why or "no boat at the shore")
        for timeout in (SECOND_TAP_S, SAIL_S):
            # Not seen any more: the first tap worked and the picture is changing.
            hand.press("boat_home", self._home_boat)
            _, there = hand.wait_screen(*NIGHT_ARRIVAL, timeout_s=timeout)
            if there:
                log.info(format_event("night_arrived"))
                return
            if hand.screen(hand.frame()) is not Screen.VILLAGE:
                _, there = hand.wait_screen(*NIGHT_ARRIVAL, timeout_s=SAIL_S)
                if there:
                    log.info(format_event("night_arrived"))
                    return
                break
        hand.lost(hand.frame(), "the boat did not sail to the night village")

    # -- the view ------------------------------------------------------------------------
    def restore_view(self, find: MapFinder = find_boat) -> bool:
        """Bring the village into a view in which ``find`` gives a point that may be tapped:
        a landmark alone is not enough, the boat may lie under the counters or outside its
        band. False: not possible."""
        hand, pans = self.hand, 0
        for move in range(MAX_MOVES + 1):
            frame = hand.frame()
            if hand.screen(frame) is not Screen.NIGHT_VILLAGE:
                return False
            view = night_view(frame)
            if view.ok and find(frame, view) is not None:
                return True
            if move == MAX_MOVES:
                break
            if view.ok:
                if pans >= MAX_PANS or hand.tapper.left("pan") <= 0:
                    break
                pans += 1
                hand.tapper.pan(*_way(view))
            elif move == 0 and self._wheel():
                pass
            elif outpost_shown(frame):
                if hand.tapper.left("to_village") <= 0:
                    break
                hand.tapper.swipe("to_village")
            else:
                if hand.tapper.left("view_down") <= 0:
                    break
                hand.tapper.swipe("view_down")
            hand.sleep(REST_S)
        hand.save(hand.frame(), "night_view_lost")
        log.warning(format_event("night_view_lost"))
        return False

    def _wheel(self) -> bool:
        if self.hand.tapper.left("wheel") <= 0:
            return False
        try:
            self.hand.tapper.wheel(WHEEL_OUT)
        except InputError:
            return False  # adb has no wheel
        return True

    # -- back ----------------------------------------------------------------------------
    def back(self) -> bool:
        """Close what is open, sail home and prove the home village. False: not there."""
        hand = self.hand
        tried: dict[Screen, int] = {}
        for _ in range(MAX_STEPS):
            frame = hand.frame()
            screen = hand.screen(frame)
            if screen is Screen.VILLAGE:
                if hand.wait_screen(Screen.VILLAGE)[1]:
                    log.info(format_event("night_home"))
                    return True
                continue
            if screen in OVERLAYS and screen is not Screen.NOTIFICATION_POPUP:
                return False
            if screen in BATTLES:
                known = (Screen.NIGHT_RESULT, Screen.NIGHT_STAR_BONUS, Screen.NIGHT_VILLAGE)
                if not hand.wait_screen(*known, timeout_s=BATTLE_S)[1]:
                    return False
                continue
            if screen is Screen.NIGHT_VILLAGE:
                kind, step = "boat_back", self._sail_home
            elif screen is Screen.NOTIFICATION_POPUP:
                kind = "not_now"
                step = lambda at=screen: self._close("not_now", hand.not_now, at)  # noqa: E731
            elif screen in CLOSERS:
                kind, find = CLOSERS[screen]
                step = lambda kind=kind, find=find, at=screen: self._close(kind, find, at)  # noqa: E731
            else:
                if not hand.wait(self._known, PASS_S)[1]:
                    break
                continue
            tried[screen] = tried.get(screen, 0) + 1
            if tried[screen] > MAX_SAME or hand.tapper.left(kind) <= 0:
                break
            step()
        hand.save(hand.frame(), "night_stuck")
        log.warning(format_event("night_stuck"))
        return False

    def _known(self, frame: Frame) -> bool:
        screen = self.hand.screen(frame)
        return screen is not Screen.UNKNOWN and screen is not Screen.LOADING

    def _close(self, kind: str, find: Finder, shown: Screen) -> None:
        """The point counts only on a frame that still shows the window."""
        still = lambda frame: find(frame) if self.hand.screen(frame) is shown else None  # noqa: E731
        self.hand.press(kind, still)
        self.hand.wait(lambda frame: self.hand.screen(frame) is not shown, CLOSE_S)

    def _sail_home(self) -> None:
        if not self.restore_view():
            return
        hand = self.hand
        if hand.press("boat_back", find_boat) is None:
            return
        # The shore of the night village is gone first, then the home village is there.
        hand.wait(lambda frame: hand.screen(frame) is Screen.VILLAGE, SAIL_S)
