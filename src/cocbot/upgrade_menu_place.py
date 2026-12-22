"""A FREE "New" row of the builder menu, claimed and placed where the game puts it.

Recorded by hand on 21.12. (``captures/en/more``: 231830 menutop, 231844 craft1, 231857
craft2): the row "Crafting Station / New / FREE" tapped by its name closes the menu and
shows the building on the village at a spot the game picked, its footprint tinted green,
the red X and the green check right above it; the check places it (nothing is paid, the
building stands selected with its name banner).

``FreePlacement._place_free`` (mixed into ``MenuUpgrade``), input only through
``MenuTapper``:

1. tap the row's name (``MenuTapper.entry``: the "i" of the row is never tapped);
2. two fresh looks must each show the placement: the red X, the LIT green check beside
   it (``find_placement``) at the same place, and the footprint under them green
   (``footprint``: GREEN, never RED or UNSURE);
3. only then the green check (``MenuTapper.place``: frames A and B again, the same
   checks, the forbidden areas of the village);
4. proven placed: two looks in a row at the lit village without the X and the check
   (the building banner or the plain village); then one tap on open grass found on the
   frame itself (``deselect_free``: the selected new building shows no bar the vision
   knows), and home as every call (``MenuHome``).

Anything else before the check (no placement, a red or unsure footprint, the check not
lit): the frame is captured (``menu_new_free_*``), the red X is tapped (nothing is paid)
and the call ends aborted for free (``menu_backoff``, not a stop for the run) when it
finds its way home; an entry that leads to another screen than the village, the menu or
the placement ends ``stuck`` (the menu stops for the run, nothing more is tapped). After
the check, a placement not proven ends ``unverified`` (the menu stops for the run). A
call that did not end placed refuses the row for the rest of the run
(``refuse_free``): the next calls choose among the other rows.
"""

import logging

import numpy as np

from cocbot.dimming import is_dimmed
from cocbot.geometry import Frame, Point, Region
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_points import PLACE_PAIR_DX, PLACE_SAME_PX
from cocbot.upgrade_menu_screens import Placement, find_placement
from cocbot.upgrade_menu_verify import LOOK_S
from cocbot.upgrade_menu_vision import MenuRow
from cocbot.upgrade_menu_walls_run import MenuEnd
from cocbot.upgrade_result import UpgradeStatus
from cocbot.upgrade_tap import EITHER

log = logging.getLogger("cocbot.upgrade")

Ended = tuple[UpgradeStatus, str]
GREEN, RED, UNSURE = "green", "red", "unsure"
# The footprint is searched below the two buttons: x within FOOT_DX of their middle,
# y from FOOT_TOP to FOOT_BOTTOM below their centres (craft1: the 3x3 footprint of the
# Crafting Station lies 60..175 px below, the buttons reach 23 px below).
FOOT_DX = 130
FOOT_TOP, FOOT_BOTTOM = 30, 180
# The footprint's outline is drawn in pure green or pure red: one channel at least
# LINE_HIGH, the two others at most LINE_LOW and within LINE_EVEN of each other (the lime
# move arrows, grass, fire and roofs are not). Counted below the buttons: craft1 232
# green / 53 red, c8 (Squad Barracks, green) 480 / 27, e12 (red, the check grey) 0 / 550;
# 150 captured villages: at most 22 green (red UI is common).
LINE_HIGH, LINE_LOW, LINE_EVEN = 200, 80, 40
FOOT_MIN_PIXELS = 100
# One colour must count at least this many times the other.
FOOT_RATIO = 3
# Looks at the village after the check until the placement is proven gone.
PLACED_LOOKS = 2


def _foot_region(frame: Frame, placement: Placement) -> Region | None:
    """Below the buttons (the check where the X's partner stands when it is not lit)."""
    cancel = placement.cancel
    confirm = placement.confirm or Point(cancel.x + PLACE_PAIR_DX, cancel.y)
    middle, low = (cancel.x + confirm.x) // 2, max(cancel.y, confirm.y)
    x0, x1 = max(middle - FOOT_DX, 0), min(middle + FOOT_DX, frame.shape[1])
    top, y1 = low + FOOT_TOP, min(low + FOOT_BOTTOM, frame.shape[0])
    if x1 - x0 < FOOT_DX or y1 - top < (FOOT_BOTTOM - FOOT_TOP) // 2:
        return None
    return Region(x0, top, x1 - x0, y1 - top)


def outline_pixels(frame: Frame, region: Region) -> tuple[int, int]:
    """(green, red): the pixels of ``region`` coloured like a footprint's outline."""
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]

    def line(main: np.ndarray, one: np.ndarray, two: np.ndarray) -> int:
        low = (one <= LINE_LOW) & (two <= LINE_LOW) & (np.abs(one - two) <= LINE_EVEN)
        return int(((main >= LINE_HIGH) & low).sum())

    return line(green, red, blue), line(red, green, blue)


def footprint(frame: Frame, placement: Placement) -> str:
    """GREEN when the footprint under the buttons is outlined green (the game accepts
    the spot), RED when red, UNSURE otherwise (neither clearly, no room below)."""
    region = _foot_region(frame, placement)
    if region is None:
        return UNSURE
    green, red = outline_pixels(frame, region)
    if green >= FOOT_MIN_PIXELS and green >= FOOT_RATIO * red:
        return GREEN
    if red >= FOOT_MIN_PIXELS and red >= FOOT_RATIO * green:
        return RED
    return UNSURE


def placement_problem(frame: Frame) -> tuple[Point | None, str]:
    """(the green check, "") when ``frame`` shows a placement that may be confirmed:
    the red X, the lit check beside it, the footprint green; else (None, why)."""
    placement = find_placement(frame)
    if placement is None:
        return None, "no placement"
    tint = footprint(frame, placement)
    if tint == RED:
        return None, "the footprint is red"
    if placement.confirm is None:
        return None, "the green check is not lit"
    if tint != GREEN:
        return None, f"the footprint is {tint}"
    return placement.confirm, ""


def confirm_point(frame: Frame) -> Point | None:
    """``MenuTapper.place``'s locator: the green check, or None (``placement_problem``)."""
    return placement_problem(frame)[0]


class FreePlacement:
    """The placement of a FREE "New" row (mixed into ``MenuUpgrade``: its tapper, home,
    waits, clock, capture, chooser and decision)."""

    def _place_free(self, row: MenuRow) -> Ended:
        """``_claim``; a call that did not end placed refuses the row for the run (the
        chooser leaves the list to the other rows), whatever ended it."""
        try:
            ended = self._claim(row)
        except MenuEnd:
            self._refuse_for_run()
            raise
        if ended[0] is not UpgradeStatus.DONE:
            self._refuse_for_run()
        return ended

    def _refuse_for_run(self) -> None:
        item = self._decision.item if self._decision is not None else None
        if item:
            self._chooser.refuse_free(item)
            log.warning(format_event("menu_new_free_skipped", item=item) + " - for this run")

    def _claim(self, row: MenuRow) -> Ended:
        log.info(format_event("menu_new_free_entry", item=row.name_id))
        outcome = self.tapper.entry(row.signature())
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the entry tap was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        try:
            self._wait(Screen.PLACEMENT, "the placement did not show")
        except MenuEnd as end:
            log.warning(format_event("menu_new_free_refused", why=end.reason))
            self._snap("menu_new_free_no_placement")
            raise
        why = self._two_looks()
        if not why:
            outcome = self.tapper.place(confirm_point, f"{row.name_id}:green_check")
            why = "" if outcome.sent else f"the green check was withheld: {outcome.why}"
        if why:
            return self._refuse(why)
        log.info(format_event("menu_new_free_confirmed", item=row.name_id))
        self._sleep(self._after_tap_s)
        why = self._placed()
        if why:
            log.warning(format_event("menu_new_free_unproven", item=row.name_id, why=why))
            self._snap("menu_new_free_unproven")
            return UpgradeStatus.UNVERIFIED, f"menu_new_free: placed? {why}"
        log.info(format_event("menu_new_free_placed", item=row.name_id))
        self._deselect_placed()
        return UpgradeStatus.DONE, f"menu_new_free: {row.name_id} placed for free"

    def _two_looks(self) -> str:
        """ "" when two fresh looks show the same placement that may be confirmed."""
        found: list[Point] = []
        for index in range(2):
            if index:
                self._sleep(LOOK_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is not Screen.PLACEMENT:
                return f"the screen is {screen.value}"
            if is_dimmed(frame) is not False:
                return "the frame is dimmed"
            point, why = placement_problem(frame)
            if point is None:
                return why
            if found and max(abs(point.x - found[0].x), abs(point.y - found[0].y)) > PLACE_SAME_PX:
                return "the placement moved between the looks"
            found.append(point)
        return ""

    def _refuse(self, why: str) -> Ended:
        """Capture, tap the red X (nothing is paid), end aborted for free."""
        log.warning(format_event("menu_new_free_refused", why=why))
        self._snap("menu_new_free_refused")
        frame = self.tapper.shot()
        if self.tapper.screen(frame) is Screen.PLACEMENT and self.tapper.remaining("place_cancel"):
            outcome = self.tapper.cancel_placement()
            log.info(
                format_event("menu_new_free_cancel", sent=outcome.sent, why=outcome.why or "-")
            )
            if outcome.sent:
                self._sleep(self._after_tap_s)
        return UpgradeStatus.ABORTED, f"menu_new_free: {why}"

    def _placed(self) -> str:
        """ "" once PLACED_LOOKS looks in a row show the lit village without the
        placement's buttons, within verify_s; else why not."""
        deadline = self._clock() + self._verify_s
        alike = 0
        while True:
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is Screen.VILLAGE and is_dimmed(frame) is False:
                alike = alike + 1 if find_placement(frame) is None else 0
            else:
                alike = 0
            if alike >= PLACED_LOOKS:
                return ""
            if self._clock() >= deadline:
                return f"the placement did not end (the screen is {screen.value})"
            self._sleep(LOOK_S)

    def _deselect_placed(self) -> None:
        """One tap on open grass: the new building stands selected, its bar unknown."""
        outcome = self.home.tapper.deselect_free(selected=EITHER)
        if outcome.sent:
            log.info(format_event("menu_new_free_deselect"))
            self._sleep(self._after_tap_s)
        else:
            log.info(format_event("menu_new_free_deselect_skipped", why=outcome.why))

    def _snap(self, label: str) -> None:
        if self._capture is not None:
            self._capture(self.tapper.shot(), label)
