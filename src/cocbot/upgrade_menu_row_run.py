"""A whole row of walls in one purchase (``walls_select_row``), a step of a wall round of
``upgrade_menu_walls_run``. Input only through ``MenuTapper``.

Once the wall row of the list is tapped and the bar of one wall stands (checked as for a
single wall), ``_whole_row``:

1. taps "Select Row" (``wall_select_row``) when at least two walls may be bought (the
   list row's count, the walls left to this call, the storage above its reserve);
2. waits for the bar of the row (``row_bar_problem``: "Rotate Row", the same level, two
   beige buttons, both totals read and equal, no gem) on two alike looks, and decides
   (``total_problem``): the total is a multiple of the single price, two walls or more, no
   more than may be bought, no more than the storage holds above its reserve;
3. taps the button of the paying resource (``wall_row_buy``) and wants "Upgrade Walls" to
   ask exactly that total of exactly that resource on two looks in a row, then taps
   "Okay" (``wall_row_okay``), once, checked again on frames A and B;
4. proves the payment: the counter dropped by exactly the total (``verify_payment``).
   Not proven: the call ends and buys nothing more.

A row that may not be bought, and a bar or dialog that is not read (the dialog is then
left by "Cancel"), leads back to one wall: another wall row of the page (without one: the
row itself, which deselects it) is tapped, then the row itself, and the single purchase
goes on with all of its own checks. The first of these taps makes the list jump to its top
(live 23.12.): it is swiped back in between. No further "Select Row" is tried in that call.
"Rotate Row" and "Upgrade More" are never tapped: no input kind reaches them.
"""

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from cocbot.geometry import Frame, Point
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import same_row
from cocbot.upgrade_menu_points import ROW_CANCEL_POINT, ROW_OKAY_POINT
from cocbot.upgrade_menu_tap import entry_problem
from cocbot.upgrade_menu_verify import LOOK_S
from cocbot.upgrade_menu_vision import MenuRow, is_builder_menu, read_page
from cocbot.upgrade_menu_wall_flow import bar_check, selected_problem, settled_check, wait_bar
from cocbot.upgrade_menu_wall_row import (
    read_row_bar,
    row_bar_problem,
    row_dialog_problem,
    row_dialog_shown,
    select_row_point,
    total_problem,
)
from cocbot.upgrade_result import MenuEnd, UpgradeStatus
from cocbot.upgrade_tap import Outcome

if TYPE_CHECKING:
    from cocbot.upgrade_menu_walls_run import Village

log = logging.getLogger("cocbot.upgrade")

Ended = tuple[UpgradeStatus, str]
# Tries of one tap whose frame A or B failed (nothing was sent then).
TAP_TRIES = 3


class WallRows:
    """The row purchase of a ``MenuUpgrade`` call (mixed into it through ``WallRounds``)."""

    def _whole_row(
        self, row: MenuRow, pay: str, village: "Village"
    ) -> "tuple[UpgradeStatus, str, Village, int] | None":
        """(how it ended, why, the village after it, the walls bought); None: nothing was
        paid and the single purchase may go on."""
        held = village.resources.get(pay)
        if not self._cfg.walls_select_row or self._rows_off or held is None:
            return None
        if row.badge is None or row.price is None:
            return None
        price, level = row.price, row.badge - 1
        most = min(row.count or 0, self._wall_budget - self._walls_bought)
        spendable = held - self._cfg.reserve(pay)
        if most < 2 or 2 * price > spendable:
            return None
        ended = wait_bar(
            self.tapper, settled_check(row, pay), sleep=self._sleep, clock=self._clock,
            capture=self._capture, wait_s=self._open_s,
        )  # fmt: skip
        if ended is not None:
            return *ended, village, 0

        def select(frame: Frame) -> Point | None:
            return None if bar_check(frame, row, pay) else select_row_point(frame)

        outcome = self._tries("wall_select_row", select, f"row:{level}")
        if not outcome.sent:
            log.info(format_event("menu_row_not_selected", why=outcome.why))
            return None
        self._sleep(self._after_tap_s)
        total, why = self._row_total(row, level)
        if isinstance(why, tuple):
            return *why, village, 0
        if total is not None:
            why = total_problem(total, price=price, most=most, spendable=spendable)
        if total is None or why:
            return self._one_again(row, village, why)

        def button(frame: Frame) -> Point | None:
            bar = read_row_bar(frame)
            if selected_problem(frame, row) or row_bar_problem(bar, level=level):
                return None
            paying = [b.centre for b in bar.buttons if (b.resource, b.price) == (pay, total)]
            return paying[0] if len(paying) == 1 else None

        outcome = self._tries("wall_row_buy", button, f"{pay}:{total}")
        if not outcome.sent:
            return self._one_again(row, village, f"the row button was withheld: {outcome.why}")
        self._sleep(self._after_tap_s)
        found = self._row_dialog(total, pay)
        if isinstance(found, tuple):
            return *found, village, 0

        def okay(frame: Frame) -> Point | None:
            wrong = row_dialog_problem(frame, total=total, resource=pay)
            return None if wrong else ROW_OKAY_POINT

        if not found:
            outcome = self._tries("wall_row_okay", okay, f"{pay}:{total}")
            found = "" if outcome.sent else f"the okay was withheld: {outcome.why}"
        if found:
            ended = self._row_cancel()
            return (*ended, village, 0) if ended else self._one_again(row, village, found)
        return self._row_paid(price, pay, total, held, village)

    def _tries(self, kind: str, locate: Callable[[Frame], Point | None], target: str) -> Outcome:
        """``MenuTapper.row``, again after LOOK_S while a frame failed (nothing sent)."""
        outcome = self.tapper.row(kind, locate, target)
        for _ in range(TAP_TRIES - 1):
            if outcome.sent:
                break
            self._sleep(LOOK_S)
            outcome = self.tapper.row(kind, locate, target)
        return outcome

    def _unexpected(self, frame: Frame, screen: Screen, after: str) -> Ended:
        if screen is Screen.VILLAGE:
            return UpgradeStatus.ABORTED, f"the menu closed after {after}"
        log.warning(format_event("menu_row_unexpected", screen=screen.value, after=after))
        if self._capture is not None:
            self._capture(frame, "menu_row_unexpected")
        return UpgradeStatus.STOP_SUPERVISED, f"after {after}: {screen.value}"

    def _row_total(self, row: MenuRow, level: int) -> tuple[int | None, str | Ended]:
        """The total of the selected row, read on two alike looks in a row within open_s;
        (None, why) when it is not, or how the call ends."""
        deadline = self._clock() + self._open_s
        last: int | None = None
        while True:
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is not Screen.BUILDER_MENU:
                return None, self._unexpected(frame, screen, "Select Row")
            bar = read_row_bar(frame)
            why = "" if is_builder_menu(frame) else "the menu is not lit"
            why = why or selected_problem(frame, row) or row_bar_problem(bar, level=level)
            total = None if why else bar.buttons[0].price
            if total is not None and total == last:
                log.info(format_event("menu_row_selected", level=level, total=total))
                return total, ""
            first, last = total is not None and last is None, total
            if not first and self._clock() >= deadline:  # a good look gets its second one
                if self._capture is not None:
                    self._capture(frame, "menu_row_bar")
                return None, f"row bar: {why or 'the total changed'}"
            self._sleep(LOOK_S)

    def _row_dialog(self, total: int, pay: str) -> str | Ended:
        """ "" once two looks in a row ask ``total`` ``pay``; why not (the dialog stands and
        is to be cancelled), or how the call ends (no such dialog)."""
        deadline = self._clock() + self._open_s
        passed = 0
        while True:
            frame = self.tapper.shot()
            why = row_dialog_problem(frame, total=total, resource=pay)
            passed = 0 if why else passed + 1
            if passed >= 2:
                return ""
            if passed == 0 and self._clock() >= deadline:  # a good look gets its second one
                break
            self._sleep(LOOK_S)
        if row_dialog_shown(frame):
            if self._capture is not None:
                self._capture(frame, "menu_row_dialog")
            return f"row dialog: {why}"
        screen = self.tapper.screen(frame)
        if screen is Screen.BUILDER_MENU:
            return UpgradeStatus.ABORTED, "the row dialog did not open"
        return self._unexpected(frame, screen, "the row button")

    def _row_cancel(self) -> Ended | None:
        """Leave the dialog by "Cancel"; None once the lit menu is back."""

        def cancel(frame: Frame) -> Point | None:
            return ROW_CANCEL_POINT if row_dialog_shown(frame) else None

        outcome = self._tries("wall_row_cancel", cancel, "cancel")
        if not outcome.sent:
            return UpgradeStatus.STOP_SUPERVISED, f"the row cancel was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        deadline = self._clock() + self._open_s
        while True:
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is Screen.BUILDER_MENU and is_builder_menu(frame):
                return None
            if self._clock() >= deadline:
                return self._unexpected(frame, screen, "the row cancel")
            self._sleep(LOOK_S)

    def _one_again(
        self, row: MenuRow, village: "Village", why: str
    ) -> "tuple[UpgradeStatus, str, Village, int] | None":
        """From a selected row back to one wall of ``row`` (see the module): None once the
        row was tapped again. The single purchase then checks the bar itself."""
        self._rows_off = True
        log.info(format_event("menu_row_given_up", why=why))
        page = read_page(self.tapper.shot())
        others = [
            other
            for other in (page.rows if page is not None else ())
            if other.kind is RowKind.WALL and not same_row(other, row) and not entry_problem(other)
        ]
        # With no other wall row on the page the selected one is tapped: that deselects it
        # and the list jumps to its top as well (live 23.12.).
        for number, target in enumerate([*(others[:1] or [row]), row]):
            if number and row.badge is not None:
                try:
                    page = self._page()
                    if not others and any(same_row(r, row) and r.selected for r in page.rows):
                        return None  # still selected: another tap would deselect it
                    if not any(same_row(r, row) and not entry_problem(r) for r in page.rows):
                        # The list jumped to its top: only down, and at its end it stays.
                        self._back_to_walls(page, {row.badge: 1}, up=False)
                except MenuEnd as end:
                    # Another screen than the menu ends the call without further input.
                    if end.status is not UpgradeStatus.ABORTED:
                        raise
                    return end.status, end.reason, village, 0
            outcome = self.tapper.reselect(target.signature())
            for _ in range(TAP_TRIES - 1):
                if outcome.sent:
                    break
                self._sleep(LOOK_S)
                outcome = self.tapper.reselect(target.signature())
            if not outcome.sent:
                if self._capture is not None:
                    self._capture(self.tapper.shot(), "menu_row_way_back")
                back = f"the way back to one wall was withheld: {outcome.why}"
                return UpgradeStatus.ABORTED, back, village, 0
            self._sleep(self._after_tap_s)
        return None

    def _row_paid(
        self, price: int, pay: str, total: int, held: int, village: "Village"
    ) -> "tuple[UpgradeStatus, str, Village, int]":
        """The proof of a row whose "Okay" went out."""
        count = total // price
        # They count toward the wall limits from now on, proven or not.
        self._row_walls += count
        self._price = total
        log.info(format_event("menu_row_confirmed", walls=count, price=total, resource=pay))
        self._sleep(self._after_tap_s)
        deadline = self._clock() + self._open_s
        while row_dialog_shown(self.tapper.shot()) and self._clock() < deadline:
            self._sleep(LOOK_S)
        status, why, builders = self._prove(
            resource=pay, held=held, free=village.builders[0], price=total, taken=0, walls=count
        )
        if status is not UpgradeStatus.DONE:
            return status, why, village, 0
        self._spent += total
        self._builders = builders
        after = replace(village, resources={**village.resources, pay: held - total})
        if builders is not None:
            after = replace(after, builders=(builders, village.builders[1]))
        return status, why, after, count
