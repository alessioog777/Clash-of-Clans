"""The walls of one builder-menu call (``upgrade_menu_flow``): rings first, then the walls
paid from one storage, re-reading the list between them. Input only through ``MenuTapper``.

A call whose decision is a wall row runs ``WallRounds._walls`` instead of the single
purchase of a building. Each wall is one round (``MenuTapper.next_round`` gives the kinds
of one wall once more, never past ``walls``, the call's wall budget of the scheduler):

1. Rings (``use_wall_rings``): the DEAREST wall row the town hall allows is tapped; when
   its bar shows the blue ring button (``upgrade_menu_ring``) one ring is spent on it: the
   ring button, the blue "Confirm Wall Ring" of the wall dialog (its title the row's
   badge), the blue "1 [ring]" of "Use 1x Wall Ring"; then the list must show that row's
   count one lower (or the row gone when it held one wall) with gold and elixir
   unchanged, on two alike reads. A bar without the ring button ends the rings for the
   call: no resource is paid on that row unless it is the cheapest.
2. Resources: the CHEAPEST wall row (lowest level) that the storage of the decision
   (``pay``) still pays at ``walls_until_fraction`` (the first wall: ``farm.full_fraction``,
   the chooser's decision), through the wall bar and the wall dialog of a single purchase
   (``tap_wall_button``, ``_on_dialog``: the green confirm with the coin or the drop, never
   a gem, never a grey confirm), proven by the counter dropping by exactly the price.

With ``walls_select_row`` step 2 first tries the whole row the wall stands in
(``upgrade_menu_row_run``); the one wall is bought when that is not possible.

After the purchase of a row the list jumps to its top (live 22.12.), where a "Suggested"
wall row may stand alone ("Wall x 7", the dearest level, between the queen and a tower).
So the walls are chosen only from a page that holds the lowest level the read list still
has (``_back_to_walls``): from any other page the list is swiped down to it again.

Between walls the page on screen is read again (two alike looks): the rows re-sort and
move after each wall. A wall is chosen from it only while every wall row of the list
lies on it (a full row that is no wall right above and right below them); else, when
the page is not read alike, or when the storage fell below the fraction, the call ends
``done`` with the walls it bought; so does a later round that aborts before any button
of its wall was tapped (its bar or button not found, its row tap withheld:
``_later_round_failed``). A ring's proof looks again until ``verify_s``.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace

from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_kinds import RETURN_PAGES, RETURN_STILLS
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import (
    MenuListing,
    full_rows,
    same_page,
    same_row,
)
from cocbot.upgrade_menu_ring import (
    ring_bar_problem,
    ring_button,
    ring_confirm_point,
    ring_dialog_problem,
    ring_use_point,
    ring_use_problem,
)
from cocbot.upgrade_menu_row_run import WallRows
from cocbot.upgrade_menu_snapshot import snapshot
from cocbot.upgrade_menu_tap import entry_problem
from cocbot.upgrade_menu_verify import LOOK_S
from cocbot.upgrade_menu_vision import MenuPage, MenuRow, is_builder_menu
from cocbot.upgrade_menu_wall_flow import selected_problem, tap_wall_button, wait_bar
from cocbot.upgrade_priority import WallPicker
from cocbot.upgrade_result import MenuEnd, UpgradeStatus

log = logging.getLogger("cocbot.upgrade")

Ended = tuple[UpgradeStatus, str]
# What a ring round found: one ring spent, or no ring button on the bar.
RING_USED, NO_RING = "ring_used", "no_ring"
RING_COUNTERS = ("gold", "elixir")
PAGE_UNREAD = "the page was not read twice alike"
# Why a row with the wall's name is unread (``upgrade_menu_names.match_name``).
WALL_UNREAD = "text after wall"
# The inputs of a wall round past its row tap: once one was sent, an abort stays one.
ROUND_BUTTONS = (
    "wall_bar", "wall_ring", "ring_confirm", "ring_use", "confirm", "wall_row_buy",
    "wall_row_okay",
)  # fmt: skip
# A wall row whose count was not read holds this many for ``_walls_left``.
MANY = 999


@dataclass(frozen=True)
class Village:
    """What two alike looks at the village read before the menu opened (after a wall:
    what the call holds now)."""

    builders: tuple[int, int]
    resources: Mapping[str, int | None]


def wall_block(page: MenuPage) -> tuple[MenuRow, ...] | None:
    """The wall rows of ``page`` when all of them lie on it: a full row that is no wall
    right above and right below them, none of them cut; None otherwise. An unread row
    whose name is the wall's (its count was not read) is a wall row that is missing."""
    rows = [row for row in page.rows if row.kind is not RowKind.HEADER]
    walls = [i for i, row in enumerate(rows) if row.kind is RowKind.WALL]
    if not walls or walls != list(range(walls[0], walls[-1] + 1)):
        return None
    if walls[0] == 0 or walls[-1] == len(rows) - 1:
        return None
    above, below = rows[walls[0] - 1], rows[walls[-1] + 1]
    if WALL_UNREAD in (above.reason, below.reason):
        return None
    if above.partial or below.partial or any(rows[i].partial for i in walls):
        return None
    return tuple(rows[i] for i in walls)


def _holds(page: MenuPage, level: int) -> bool:
    """All wall rows lie on ``page``, one of them at badge ``level`` or lower."""
    return any(row.badge is not None and row.badge <= level for row in wall_block(page) or ())


def _take(left: dict[int, int], row: MenuRow, count: int) -> None:
    """``count`` walls of ``row`` are one level higher now."""
    if row.badge in left:
        left[row.badge] -= count
        left[row.badge + 1] = left.get(row.badge + 1, 0) + count


class WallRounds(WallRows):
    """The walls of a ``MenuUpgrade`` call (mixed into it: its tapper, page reads, dialog
    and its configuration)."""

    def _walls(self, first: MenuRow, pay: str, before: Village) -> Ended:
        budget = self._wall_budget
        rings = self._cfg.use_wall_rings
        picker = self._chooser if isinstance(self._chooser, WallPicker) else None
        village, row, rounds = before, first, 0
        status, why = UpgradeStatus.DONE, ""
        left = self._walls_left()
        while self._walls_bought < budget and rounds <= budget:
            if rounds:
                self.tapper.next_round()
            rounds += 1
            if self._cfg.walls_only and self._walls_bought:
                if why := self._only_done(first, pay, village):
                    break
            try:
                found_page = self._page()
                if self._walls_bought:
                    found_page = self._back_to_walls(found_page, left)
            except MenuEnd as end:
                # The rows re-sort after a wall: the walls bought stand, the call ends.
                if not self._walls_bought or end.reason != PAGE_UNREAD:
                    raise
                why = end.reason
                break
            if found_page is None:
                why = "the wall rows were not found again"
                break
            page = found_page
            target = self._target(page, village, pay, ring=rings, picker=picker, first=row)
            if target is None and rings:
                # No ring target on this page: the walls are paid as without rings.
                rings = False
                target = self._target(page, village, pay, ring=False, picker=picker, first=row)
            if target is None:
                why = "no wall row on the page may be bought now"
                break
            selected = [other for other in page.rows if other.selected]
            if not (selected and same_row(selected[0], target)):
                outcome = self.tapper.entry(target.signature())
                if not outcome.sent:
                    why = f"the wall row tap was withheld: {outcome.why}"
                    if self._later_round_failed(UpgradeStatus.ABORTED, why):
                        break
                    return UpgradeStatus.ABORTED, why
                self._sleep(self._after_tap_s)
            if rings:
                found = self._ring(target, village)
                if found == RING_USED:
                    self._walls_bought += 1
                    self._rings_used += 1
                    _take(left, target, 1)
                    continue
                if isinstance(found, tuple):
                    if self._later_round_failed(*found):
                        why = found[1]
                        break
                    return found
                # No ring button: the rings are spent; the resources go on.
                rings = False
                cheapest = self._target(page, village, pay, ring=False, picker=picker, first=row)
                if cheapest is None or not same_row(cheapest, target):
                    continue
            count = 1
            whole = self._whole_row(target, pay, village) if picker is not None else None
            if whole is not None:
                status, why, village, count = whole
            else:
                status, why, village = self._paid_wall(target, pay, village)
            if status is not UpgradeStatus.DONE:
                if self._later_round_failed(status, why):
                    status = UpgradeStatus.DONE
                    break
                return status, why
            self._walls_bought += count
            _take(left, target, count)
            if picker is None or not self._menu_stayed():
                why = "one wall" if picker is None else "the menu closed after the wall"
                break
        log.info(
            format_event(
                "menu_walls_end", walls=self._walls_bought, rings=self._rings_used,
                spent=self._spent, why=why or "-",
            )
        )  # fmt: skip
        if not self._walls_bought:
            return UpgradeStatus.NOTHING_ELIGIBLE, why
        return status, ""

    def _only_done(self, first: MenuRow, pay: str, village: Village) -> str:
        raise NotImplementedError  # ``upgrade_menu_walls_only``

    def _later_round_failed(self, status: UpgradeStatus, why: str) -> bool:
        """Whether a round that ends ``status`` ends the call ``done`` instead: an abort
        before any button of this round's wall was tapped (its row tap withheld, its bar
        or its button not found) after at least one wall was bought. The walls bought
        stand; the call goes home as usual and the menu is not stopped for the run (live
        21.12., run 66). A dialog that fails its check stays an abort."""
        if status is not UpgradeStatus.ABORTED or not self._walls_bought:
            return False
        if any(self.tapper.used(kind) for kind in ROUND_BUTTONS):
            return False
        log.warning(format_event("menu_wall_round_failed", walls=self._walls_bought, why=why))
        return True

    # -- the page of the walls -------------------------------------------------------

    def _walls_left(self) -> dict[int, int]:
        """The walls of each badge level in the list this call read (empty: none read)."""
        left: dict[int, int] = {}
        for row in self._listing.rows if self._listing is not None else ():
            if row.kind is RowKind.WALL and row.badge is not None:
                left[row.badge] = left.get(row.badge, 0) + (row.count or MANY)
        return left

    def _menu_stayed(self) -> bool:
        """Whether the menu still shows, the question for notifications answered."""
        for _ in range(2):
            if self.tapper.screen(self.tapper.shot()) is Screen.BUILDER_MENU:
                return True
            if not self.home.answered(self.tapper):
                return False
        return False

    def _back_to_walls(
        self, page: MenuPage, left: Mapping[int, int], *, up: bool = True
    ) -> MenuPage | None:
        """``page`` when all wall rows lie on it down to the lowest level ``left``; else the
        list swiped down until a page does, and from its end up again: after a wall was
        paid the rows re-sort, and the walls may lie above the page (live 23.12., the page
        stood at the end). None when no page does; without ``up`` the list is then at its
        end, where walls that are its last rows lie (``wall_block`` needs a row below)."""
        lowest = min((badge for badge, count in left.items() if count > 0), default=None)
        if lowest is None or _holds(page, lowest):
            return page
        if not self.tapper.more_pages():
            return None
        log.info(format_event("menu_walls_return", level=lowest, number=self.tapper.returns))
        stills, forward = 0, True
        for _ in range(RETURN_PAGES):
            outcome = self._swipe(forward=forward)
            if not outcome.sent:
                log.info(format_event("menu_page_refused", why=outcome.why))
                return None
            before, page = page, self._page()
            if _holds(page, lowest):
                return page
            stills = stills + 1 if same_page(before, page) else 0
            if stills >= RETURN_STILLS:
                if not forward or not up:
                    break
                log.info(format_event("menu_walls_above", level=lowest))
                stills, forward = 0, False
        return None

    # -- choosing on the page --------------------------------------------------------

    def _target(
        self,
        page: MenuPage,
        village: Village,
        pay: str,
        *,
        ring: bool,
        picker: WallPicker | None,
        first: MenuRow,
    ) -> MenuRow | None:
        """The wall row of ``page`` to buy next: the dearest for a ring, else the cheapest
        that ``pay`` still pays; the decision's row ``first`` for the first wall paid
        with a resource (and without a picker, only it)."""
        if picker is None or (not ring and not self._walls_bought):
            if self._walls_bought:
                return None
            shown = [row for row in page.rows if not row.partial and same_row(row, first)]
            return shown[0] if len(shown) == 1 else None
        block = wall_block(page)
        if block is None:
            return None
        listing = MenuListing(tuple(full_rows(page.rows)), complete=True, reason="page")
        snap = snapshot(
            listing,
            resources=village.resources,
            storage_caps=self._caps,
            builders=village.builders,
            town_hall_level=self._th,
        )
        fill = self._cfg.walls_until_fraction if self._walls_bought else picker.wall_min_fill
        found = picker.wall_rows(snap, pay=None if ring else pay, min_fill=fill)
        if not found:
            return None
        index = max(found, key=lambda f: f[1])[0] if ring else min(found, key=lambda f: f[1])[0]
        row = listing.rows[index]
        if row.selected:
            return row
        return None if entry_problem(row) else row

    # -- one wall paid with a resource ---------------------------------------------------

    def _paid_wall(
        self, row: MenuRow, pay: str, village: Village
    ) -> tuple[UpgradeStatus, str, Village]:
        ended = tap_wall_button(
            self.tapper, row, pay, sleep=self._sleep, clock=self._clock,
            capture=self._capture, wait_s=self._open_s,
        )  # fmt: skip
        if ended is not None:
            return *ended, village
        self._sleep(self._after_tap_s)
        spent = self._spent
        status, why = self._on_dialog(row, "wall", pay, village)
        if status is not UpgradeStatus.DONE:
            return status, why, village
        price = self._spent
        self._spent = spent + price
        held = village.resources.get(pay)
        resources: Mapping[str, int | None] = {
            **village.resources,
            pay: None if held is None else held - price,
        }
        builders = village.builders
        if self._builders is not None:
            builders = (self._builders, builders[1])
        return status, why, replace(village, resources=resources, builders=builders)

    # -- one wall ring -----------------------------------------------------------------

    def _ring(self, row: MenuRow, village: Village) -> str | Ended:
        """RING_USED once a ring upgraded a wall of ``row`` (proven), NO_RING when its bar
        has no ring button; else how the call ends."""
        assert row.badge is not None and row.price is not None
        level, price = row.badge - 1, row.price

        def bar(frame) -> str:
            return selected_problem(frame, row) or ring_bar_problem(frame, level=level, price=price)

        ended = wait_bar(
            self.tapper, lambda f: selected_problem(f, row) or self._plain_bar(f, row),
            sleep=self._sleep, clock=self._clock, capture=self._capture, wait_s=self._open_s,
        )  # fmt: skip
        if ended is not None:
            return ended
        frame = self.tapper.shot()
        if bar(frame) == "no_ring" and bar(self.tapper.shot()) == "no_ring":
            log.info(format_event("menu_wall_no_ring", level=level))
            return NO_RING

        def locate(frame):
            return None if bar(frame) else ring_button(frame)

        outcome = self.tapper.ring("wall_ring", locate, f"ring:{row.badge}")
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the ring button tap was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        frame = self._wait(Screen.UPGRADE_DIALOG, "the ring dialog did not open")
        for index in range(2):
            if index:
                self._sleep(LOOK_S)
                frame = self.tapper.shot()
            why = ring_dialog_problem(frame, row.badge)
            if why:
                if self._capture is not None:
                    self._capture(frame, f"menu_ring_dialog_{why}")
                return UpgradeStatus.ABORTED, f"ring dialog check {why}"
        outcome = self.tapper.ring(
            "ring_confirm", lambda f: ring_confirm_point(f, row.badge), f"ring_confirm:{row.badge}"
        )
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the ring confirm was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        ended = self._ring_use()
        if ended is not None:
            return ended
        return self._ring_proven(row, village)

    def _plain_bar(self, frame, row: MenuRow) -> str:
        """The bar of ``row``'s wall, whatever its ring button shows."""
        why = ring_bar_problem(frame, level=row.badge - 1, price=row.price)
        return "" if why == "no_ring" else why

    def _ring_use(self) -> Ended | None:
        """Wait for "Use 1x Wall Ring" (two alike looks) and tap its blue "1 [ring]"."""
        deadline = self._clock() + self._open_s
        passed = 0
        while passed < 2:
            frame = self.tapper.shot()
            passed = passed + 1 if not ring_use_problem(frame) else 0
            if passed >= 2:
                break
            if passed == 0 and self._clock() >= deadline:  # a good look gets its second one
                if self._capture is not None:
                    self._capture(frame, "menu_ring_use")
                return UpgradeStatus.STOP_SUPERVISED, "the wall ring window did not show"
            self._sleep(LOOK_S)
        outcome = self.tapper.ring("ring_use", ring_use_point, "ring_use")
        if not outcome.sent:
            return UpgradeStatus.STOP_SUPERVISED, f"the ring use was withheld: {outcome.why}"
        log.info(format_event("menu_ring_used"))
        return None

    def _ring_proven(self, row: MenuRow, village: Village) -> str | Ended:
        """RING_USED when the lit menu shows one wall less in ``row`` and gold and elixir
        as before, read alike twice within verify_s; else unverified."""
        deadline = self._clock() + self._verify_s
        held = {name: village.resources.get(name) for name in RING_COUNTERS}
        seen = "nothing"
        while self._clock() < deadline:
            self._sleep(LOOK_S)
            frame = self.tapper.shot()
            if self.tapper.screen(frame) is not Screen.BUILDER_MENU or not is_builder_menu(frame):
                seen = "the menu is not back"
                asked = self.tapper.screen(frame) is Screen.NOTIFICATION_POPUP
                if asked and self.home.answered(self.tapper):
                    deadline = self._clock() + self._verify_s
                continue
            seen = self._ring_counted(row, held)
            if not seen:
                log.info(format_event("menu_ring_proven", level=row.badge, count=row.count))
                return RING_USED
        if self._capture is not None:
            self._capture(self.tapper.shot(), "menu_ring_unproven")
        return UpgradeStatus.UNVERIFIED, f"the wall ring is not proven: {seen}"

    def _ring_counted(self, row: MenuRow, held: Mapping[str, int | None]) -> str:
        try:
            page = self._page()
        except MenuEnd as end:
            # A page not read alike (or the menu not lit, not back): looked at again
            # until verify_s; only a stuck screen ends the call.
            if end.status is not UpgradeStatus.ABORTED:
                raise
            return end.reason
        block = wall_block(page)
        if block is None:
            return "the wall rows are not all on the page"
        before = row.count or 1
        same = [other for other in block if other.badge == row.badge]
        now = same[0].count or 1 if same else 0
        if len(same) > 1 or now != before - 1:
            return f"the level {row.badge} row holds {now}, not {before - 1}"
        values = self._read_hud(self.tapper.shot(), Screen.BUILDER_MENU)
        for name, value in held.items():
            if value is not None and values.get(name) != value:
                return f"{name} reads {values.get(name)}, not {value}"
        return ""
