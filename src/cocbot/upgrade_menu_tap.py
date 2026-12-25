"""The only path from the builder-menu feature to ``device.tap`` and ``device.swipe``.

``MenuTapper`` takes no coordinate from its caller: it is named a target (open the menu,
page the list, tap the entry with a row signature, close the menu or a window, cancel a
placement) and finds the point itself. Every input passes the same gates, in this order:

1. ``KINDS``: a static table of the screen each kind is sent on and the bands its point
   must lie in; ``check_menu_point`` refuses any other point (``UpgradeError``). While the
   menu or a window opened from it is shown, all of x < 808 is forbidden (only a wall's
   bar may lie there), and so are the panel's filter, title, tabs, price and icon columns,
   the dialog's gold-pass banner and blue magic-item button and the popup's "Okay".
2. Frame A is taken and checked (screen, lit, the target found); frame B is taken right
   before the send and checked again, the target at the same place.
3. Rows: an entry is tapped only on an idle row (``busy`` and ``locked`` proven False, no
   gem, not cut, not selected) that is fully visible with a margin to both list edges,
   and never on the "i" of a "New" row. A swipe's start, end and whole path keep off every
   row that is not plain (new, unknown, busy, locked, selected, cut, with a gem, the town
   hall); a page is swiped on the first of its paths (``SWIPES``) that does, else on a
   free span of plain rows (``upgrade_menu_swipe``).
4. The budget of the kind and of the call (``MENU_BUDGETS``, ``MENU_MAX_INPUTS``) and the
   limiter (one input per target every ``KEY_INTERVAL_S``).

``confirm`` taps the green button of a dialog opened from the menu, once per call, after
the caller's full dialog check passed on frames A and B. ``wall_bar`` taps the beige
"Upgrade" of a wall selected from the menu, where the caller's locator (the whole bar
checked, ``upgrade_menu_wall.wall_button``) finds it on frames A and B; the blue ring
button, "Info", "Select Row" and "Upgrade More" are forbidden areas for it. A wall ring
is three kinds, one input each per round (``upgrade_menu_ring``): ``wall_ring`` (the
blue ring button, its own carve-out), ``ring_confirm`` (the blue "Confirm Wall Ring")
and ``ring_use`` (the blue "1" of the small window). ``next_round`` starts the next wall
of a call (its kinds and the confirm again, a few inputs more, at most MAX_WALL_ROUNDS).
``row`` taps the buttons of a whole row of walls (``ROW_KINDS``: "Select Row", the row's
beige button, "Okay" once per round, "Cancel"; ``upgrade_menu_wall_row``), ``reselect`` a
wall row of the list again; ``more_pages`` allows the swipes of one return to the walls.
``place`` taps the green check of a FREE building being placed (``place_confirm``, once
per call) where the caller's locator (``upgrade_menu_place``: the lit check beside the
red X over a green footprint) finds it on frames A and B.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace

from cocbot.device import Device, sends_input
from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Point, Region
from cocbot.handlers import TapLimiter
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_dialog_refused import refused_x
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_FORBIDDEN, DIALOG_X_POINT, FORBIDDEN, FRAME
from cocbot.upgrade_menu_kinds import (
    KINDS,
    MAX_RETURNS,
    MAX_WALL_ROUNDS,
    MENU_BUDGETS,
    MENU_MAX_INPUTS,
    MENU_SCREENS,
    RETURN_PAGES,
    ROW_INPUTS,
    ROW_KINDS,
    ROW_SAME_PX,
    WALL_ROUND_INPUTS,
    WALL_ROUND_KINDS,
    KindRule,
    _around,
)
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, PANEL, RowKind
from cocbot.upgrade_menu_points import (
    APPRENTICE,
    APPRENTICE_CLEARANCE,
    ENTRY_DY,
    ENTRY_MARGIN,
    ENTRY_TAP_DY,
    ENTRY_X,
    MENU_HUD_FORBIDDEN,
    MENU_X_POINT,
    NEW_INFO_BOX,
    NOTICE_FORBIDDEN,
    NOTICE_NO_POINT,
    OPEN_POINT,
    PANEL_FORBIDDEN,
    PLACE_SAME_PX,
    REFUSED_FORBIDDEN,
    RING_USE_FORBIDDEN,
    ROW_DIALOG_FORBIDDEN,
    SWIPE_MS,
    TH_BLOCKED_FORBIDDEN,
    TH_BLOCKED_X_POINT,
)
from cocbot.upgrade_menu_screens import builder_face, menu_x, not_now, placement_x, th_blocked_x
from cocbot.upgrade_menu_swipe import SWIPES, free_path, span_problem, swipe_problem, untouchable
from cocbot.upgrade_menu_vision import MenuPage, MenuRow, is_builder_menu, read_page
from cocbot.upgrade_tap import KEY_INTERVAL_S, OVERLAYS, TOO_SOON, Outcome, TapRecord
from cocbot.upgrade_vision import selection
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

# The kinds that may go left of the panel while the menu is open: a wall's bar.
BAR_KINDS = frozenset({"wall_bar", "wall_ring", "wall_select_row", "wall_row_buy"})
# The kinds whose own button lies in one of the areas kept from all others.
CARVE_OUTS = {
    "wall_ring": "wall_ring",
    "wall_select_row": "bar_upper_row",
    "wall_row_buy": "wall_ring",
}


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def _forbidden_areas(rule: KindRule, kind: str) -> dict[str, Region]:
    if kind == "ring_use":
        return dict(RING_USE_FORBIDDEN)
    if kind == "refused_x":
        return dict(REFUSED_FORBIDDEN)
    if kind in ROW_DIALOG_FORBIDDEN:
        return dict(ROW_DIALOG_FORBIDDEN[kind])
    if rule.screen is Screen.BUILDER_MENU:
        areas = {**PANEL_FORBIDDEN, **MENU_HUD_FORBIDDEN}
        if kind in CARVE_OUTS:
            del areas[CARVE_OUTS[kind]]
        return areas
    if rule.screen is Screen.UPGRADE_DIALOG:
        return dict(DIALOG_FORBIDDEN)
    if rule.screen is Screen.TH_BLOCKED:
        return dict(TH_BLOCKED_FORBIDDEN)
    if rule.screen is Screen.NOTIFICATION_POPUP:
        return dict(NOTICE_FORBIDDEN)
    areas = dict(FORBIDDEN)
    if kind == "menu_open":
        # The carve-out for the builder face; the apprentice stays out of reach.
        del areas["builder_counters"]
    return areas


def check_menu_point(kind: str, p: Point) -> Point:
    """``p`` when an input of ``kind`` may go there; else ``UpgradeError``."""
    rule = KINDS.get(kind)
    if rule is None:
        raise UpgradeError(f"the menu tapper has no input kind {kind!r}")
    where = f"{kind}: point ({p.x}, {p.y})"
    if (
        type(p.x) is not int
        or type(p.y) is not int
        or not _inside(p, Region(0, 0, FRAME.width, FRAME.height))
    ):
        raise UpgradeError(f"{where} is outside the {FRAME} frame")
    if not any(_inside(p, band) for band in rule.bands):
        raise UpgradeError(f"{where} is outside the band of {kind}")
    if rule.screen in MENU_SCREENS and p.x < PANEL.x and kind not in BAR_KINDS:
        raise UpgradeError(f"{where} lies left of the panel while the menu is open")
    for area, region in _forbidden_areas(rule, kind).items():
        if _inside(p, region):
            raise UpgradeError(f"{where} lies in the forbidden area {area}")
    if kind == "menu_open" and APPRENTICE.x - p.x < APPRENTICE_CLEARANCE:
        raise UpgradeError(f"{where} is closer than {APPRENTICE_CLEARANCE} px to the apprentice")
    return p


def entry_problem(row: MenuRow) -> str:
    """Why ``row``'s entry must not be tapped ("" when it may)."""
    if row.kind is RowKind.HEADER:
        return "a header"
    if row.kind is RowKind.NEW:
        # Its own reason "new" aside, a new row passes every check of a plain row.
        why = untouchable(replace(row, kind=RowKind.BUILDING))
        if why:
            return f"new row {why}"
    elif why := untouchable(row):
        return why
    if row.top < LIST_TOP + ENTRY_MARGIN or row.bottom > LIST_BOTTOM - ENTRY_MARGIN:
        return "too close to an edge of the list"
    return ""


def entry_point(row: MenuRow) -> Point:
    return Point(ENTRY_X, row.top + ENTRY_TAP_DY)


def point_on_rows(point: Point, rows: Sequence[MenuRow], target: MenuRow) -> str:
    """Why ``point`` must not be tapped on this page ("" when it lies on ``target``'s
    name, away from every other row and from the "i" of a "New" row)."""
    if not target.top + ENTRY_DY[0] <= point.y < target.top + ENTRY_DY[1]:
        return "the point is off the row's name line"
    for row in rows:
        if row.kind is RowKind.NEW:
            x, dy, w, h = NEW_INFO_BOX
            if _inside(point, Region(x, row.top + dy, w, h)):
                return "the point lies on the i of a new row"
        if row is not target and row.top - 2 <= point.y <= row.bottom + 2:
            return "the point touches another row"
    return ""


class MenuTapper:
    """One instance per call of the menu flow (or per stray close); ``taps`` is
    everything it sent, in order."""

    def __init__(
        self, device: Device, classifier: ScreenClassifier, clock: Callable[[], float]
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._clock = clock
        self._limiter = TapLimiter(KEY_INTERVAL_S)
        self._used: dict[str, int] = {}
        self.taps: list[TapRecord] = []
        # True once the confirm was sent: it is never sent again in this round.
        self.committed = False
        # Wall rounds after the first (``next_round``) and the inputs they add.
        self.rounds = 0
        self._max_inputs = MENU_MAX_INPUTS
        self.returns = 0  # ways back to the walls (``more_pages``)
        # The frames the last located tap looked at (A, then B when A passed).
        self.looked: list[Frame] = []

    # -- looking ---------------------------------------------------------------------

    def shot(self) -> Frame:
        return self._device.screenshot()

    def screen(self, frame: Frame) -> Screen:
        return self._classifier.classify(frame).screen

    def _on(self, frame: Frame, screen: Screen) -> str:
        """ "" when ``frame`` shows ``screen`` with nothing over it; else why not."""
        shown = self.screen(frame)
        if shown is not screen:
            return f"the screen is {shown.value}"
        if screen is Screen.BUILDER_MENU and not is_builder_menu(frame):
            return "the menu is not lit or another tab is active"
        if screen is Screen.UPGRADE_DIALOG and self._classifier.shows(
            frame, OVERLAYS | {Screen.TH_BLOCKED}
        ):
            return "a window is over the dialog"
        if screen in (Screen.VILLAGE, Screen.PLACEMENT) and is_dimmed(frame) is not False:
            return "the frame is dimmed"
        return ""

    def _page(self, frame: Frame) -> tuple[MenuPage | None, str]:
        why = self._on(frame, Screen.BUILDER_MENU)
        if why:
            return None, why
        page = read_page(frame)
        return (page, "") if page is not None else (None, "the menu is not read")

    # -- sending ---------------------------------------------------------------------

    def _budget(self, kind: str) -> int:
        return MENU_BUDGETS[kind] + (self.returns * RETURN_PAGES if kind == "menu_page" else 0)

    def remaining(self, kind: str) -> int:
        return self._budget(kind) - self._used.get(kind, 0)

    def more_pages(self) -> bool:
        """RETURN_PAGES swipes more for a way back to the walls, MAX_RETURNS times."""
        if self.returns >= MAX_RETURNS:
            return False
        self.returns += 1
        self._max_inputs += RETURN_PAGES
        return True

    def used(self, kind: str) -> int:
        """How often ``kind`` was sent (a wall kind: in this wall round)."""
        return self._used.get(kind, 0)

    def next_round(self) -> None:
        """One more wall of the same call: the kinds of a wall (WALL_ROUND_KINDS) may be
        sent once more, the confirm too, never past MAX_WALL_ROUNDS."""
        if self.rounds + 1 >= MAX_WALL_ROUNDS:
            raise UpgradeError(f"this call has had its {MAX_WALL_ROUNDS} wall rounds")
        self.rounds += 1
        self._max_inputs += WALL_ROUND_INPUTS
        self.committed = False
        for kind in WALL_ROUND_KINDS:
            self._used.pop(kind, None)

    def _send(self, kind: str, target: str, point: Point, end: Point | None = None) -> Outcome:
        point = check_menu_point(kind, point)
        if end is not None:
            end = check_menu_point(kind, end)
        if self._used.get(kind, 0) >= self._budget(kind):
            raise UpgradeError(f"the budget of this call for {kind!r} is used up")
        if len(self.taps) >= self._max_inputs:
            raise UpgradeError(f"this call has sent its {self._max_inputs} menu inputs")
        now = self._clock()
        if not self._limiter.allow(f"{kind}:{target}", now):
            return self._withheld(kind, TOO_SOON, prefix="")
        self._used[kind] = self._used.get(kind, 0) + 1
        screen = KINDS[kind].screen
        if end is None:
            self._device.tap(point)
        else:
            self._device.swipe(point, end, SWIPE_MS)
        self.taps.append(TapRecord(kind, target, point, screen, now))
        verb = "tap" if end is None else "swipe"
        event = f"menu_{verb}" if sends_input(self._device) else f"menu_would_{verb}"
        log.info(
            format_event(event, kind=kind, target=target, x=point.x, y=point.y, screen=screen.value)
        )
        return Outcome(True)

    @staticmethod
    def _withheld(kind: str, why: str, prefix: str = "frame B: ") -> Outcome:
        log.info(format_event("menu_tap_withheld", kind=kind, why=why))
        return Outcome(False, f"{prefix}{why}", withheld=True)

    # -- the targets -----------------------------------------------------------------

    def _face(self, frame: Frame) -> str:
        why = self._on(frame, Screen.VILLAGE)
        if why:
            return why
        if selection(frame):
            return "a building is selected"
        if builder_face(frame) is None:
            return "the builder face is not at the open point"
        return ""

    def open_menu(self) -> Outcome:
        """Tap the builder face above "5/5" on the plain village (nothing selected)."""
        check_menu_point("menu_open", OPEN_POINT)
        why = self._face(self.shot())
        if why:
            return Outcome(False, why)
        why = self._face(self.shot())
        if why:
            return self._withheld("menu_open", why)
        return self._send("menu_open", "builder_face", OPEN_POINT)

    def page(self, *, forward: bool) -> Outcome:
        """Swipe the list one page (``forward``: further down the list) on the first path
        of ``SWIPES`` that keeps off every row not plain, else on the longest free span
        of plain rows (``upgrade_menu_swipe.free_path``), on frames A and B."""
        paths = SWIPES[forward]
        path: tuple[Point, Point] | None = None
        check = swipe_problem
        for index in range(2):
            page, why = self._page(self.shot())
            if page is not None:
                if path is None:
                    problems = [swipe_problem(*p, page.rows) for p in paths]
                    path = next((p for p, w in zip(paths, problems, strict=True) if not w), None)
                    if path is None and (path := free_path(page.rows, forward=forward)):
                        check = span_problem
                    why = "" if path is not None else problems[0]
                else:
                    why = check(*path, page.rows)
            if why:
                return Outcome(False, why) if index == 0 else self._withheld("menu_page", why)
        assert path is not None
        return self._send("menu_page", "forward" if forward else "back", *path)

    def _entry(self, signature: tuple[object, ...], selected: bool) -> tuple[MenuRow | None, str]:
        page, why = self._page(self.shot())
        if page is None:
            return None, why
        rows = [row for row in page.rows if not row.partial and row.signature() == signature]
        if len(rows) != 1:
            return None, f"{len(rows)} rows show the signature"
        row = rows[0]
        plain = replace(row, selected=False) if selected else row
        why = entry_problem(plain) or point_on_rows(entry_point(row), page.rows, row)
        return (row, "") if not why else (None, why)

    def entry(self, signature: tuple[object, ...]) -> Outcome:
        """Tap the name of the one row with ``signature`` (``MenuRow.signature``)."""
        return self._tap_row("menu_entry", signature)

    def reselect(self, signature: tuple[object, ...]) -> Outcome:
        """Tap a wall row again while a whole row of walls is selected (its row of the
        list may be the selected one, which ``entry`` never taps)."""
        return self._tap_row("wall_reselect", signature)

    def _tap_row(self, kind: str, signature: tuple[object, ...]) -> Outcome:
        again = kind == "wall_reselect"
        first, why = self._entry(signature, again)
        if first is None:
            return Outcome(False, why)
        second, why = self._entry(signature, again)
        if second is None:
            return self._withheld(kind, why)
        if abs(second.top - first.top) > ROW_SAME_PX:
            return self._withheld(kind, "the row moved")
        if again and second.kind is not RowKind.WALL:
            raise UpgradeError("only a wall row is tapped again")
        target = f"{second.name_id}:{second.count}:{second.badge}"
        return self._send(kind, target, entry_point(second))

    def _located(
        self,
        kind: str,
        screen: Screen,
        locate: Callable[[Frame], Point | None],
        near: Point | None,
        target: str = "x",
    ) -> Outcome:
        """Tap what ``locate`` finds on ``screen``: on frames A and B at the same place
        (and within X_TOLERANCE of ``near`` when given)."""
        found: list[Point] = []
        self.looked = []
        for index in range(2):
            frame = self.shot()
            self.looked.append(frame)
            why = self._on(frame, screen)
            point = None if why else locate(frame)
            if not why and point is None:
                why = "the button is not found"
            elif point is not None and near is not None and not _inside(point, _around(near)):
                why = f"the button is at ({point.x}, {point.y})"
            elif point is not None and found and _moved(point, found[0]):
                why = "the button moved"
            if why or point is None:
                return Outcome(False, why) if index == 0 else self._withheld(kind, why)
            found.append(point)
        return self._send(kind, target, found[1])

    def close_menu(self) -> Outcome:
        """Tap the red X of the open menu."""
        return self._located("menu_x", Screen.BUILDER_MENU, menu_x, MENU_X_POINT)

    def close_th_blocked(self) -> Outcome:
        """Tap the X of "Upgrade Locked" (never "Okay")."""
        return self._located("th_x", Screen.TH_BLOCKED, th_blocked_x, TH_BLOCKED_X_POINT)

    def close_notice(self) -> Outcome:
        """Tap "Not now" of the question for notifications (never "Yes")."""
        return self._located("notice_no", Screen.NOTIFICATION_POPUP, not_now, NOTICE_NO_POINT)

    def close_dialog(self) -> Outcome:
        """Tap the red X of an upgrade dialog opened from the menu."""
        return self._located(
            "dialog_x", Screen.UPGRADE_DIALOG, lambda _: DIALOG_X_POINT, DIALOG_X_POINT
        )

    def close_refused(self) -> Outcome:
        """Tap the red X of a "Supercharge" or "(Locked)" window, never its buttons."""
        return self._located("refused_x", Screen.UNKNOWN, refused_x, DIALOG_X_POINT)

    def wall_bar(self, locate: Callable[[Frame], Point | None], target: str) -> Outcome:
        """Tap the beige "Upgrade" of the wall selected from the menu where ``locate``
        finds it (None: the bar fails a check) on frames A and B at the same place."""
        return self._located("wall_bar", Screen.BUILDER_MENU, locate, None, target)

    def ring(self, kind: str, locate: Callable[[Frame], Point | None], target: str) -> Outcome:
        """Tap a wall-ring button (``wall_ring``, ``ring_confirm``, ``ring_use``) where
        ``locate`` finds it (None: its window fails a check) on frames A and B."""
        if kind not in ("wall_ring", "ring_confirm", "ring_use"):
            raise UpgradeError(f"{kind!r} is no wall-ring input")
        return self._located(kind, KINDS[kind].screen, locate, None, target)

    def row(self, kind: str, locate: Callable[[Frame], Point | None], target: str) -> Outcome:
        """Tap a button of a whole row of walls (``ROW_KINDS``) where ``locate`` finds it
        (None: a check fails) on frames A and B; "Okay" commits the round like a confirm."""
        if kind not in ROW_KINDS:
            raise UpgradeError(f"{kind!r} is no input of a row of walls")
        if kind == "wall_row_okay" and self.committed:
            raise UpgradeError("the confirm was sent already by this call: never twice")
        outcome = self._located(kind, KINDS[kind].screen, locate, None, target)
        if outcome.sent and kind == "wall_select_row":
            self._max_inputs += ROW_INPUTS
        if outcome.sent and kind == "wall_row_okay":
            self.committed = True
        return outcome

    def confirm(self, check: Callable[[Frame], str]) -> Outcome:
        """Tap the green confirm of the upgrade dialog, once: ``check`` gives "" for a
        frame whose dialog passes every check of the caller (the same price as before)."""
        if self.committed:
            raise UpgradeError("the confirm was sent already by this call: never twice")
        check_menu_point("confirm", CONFIRM_POINT)
        for index in range(2):
            frame = self.shot()
            why = self._on(frame, Screen.UPGRADE_DIALOG) or check(frame)
            if why:
                return Outcome(False, why) if index == 0 else self._withheld("confirm", why)
        outcome = self._send("confirm", "green", CONFIRM_POINT)
        if outcome.sent:
            self.committed = True
        return outcome

    def place(self, locate: Callable[[Frame], Point | None], target: str) -> Outcome:
        """Tap the green check of a building being placed where ``locate`` finds it (None:
        the placement fails a check of the caller) on frames A and B at the same place."""
        return self._located("place_confirm", Screen.PLACEMENT, locate, None, target)

    def cancel_placement(self) -> Outcome:
        """Tap the red X of a building being placed (nothing is paid)."""
        return self._located("place_cancel", Screen.PLACEMENT, placement_x, None)


def _moved(point: Point, before: Point) -> bool:
    return abs(point.x - before.x) > PLACE_SAME_PX or abs(point.y - before.y) > PLACE_SAME_PX
