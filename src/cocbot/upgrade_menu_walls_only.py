"""Walls only (``[upgrade.menu] walls_only``, ``cocbot run --walls-only``): a menu call that
looks for nothing but a wall row and starts no building, hero, "New" row or town hall.

The usual call reads the whole list to its proven end before it chooses. A list without a
town hall row (the last town hall, 19: live 27.12., more than 60 rows) never proves its end
that way, so nothing was ever bought there. This call pages down from the top and stops at
the first page that shows a wall it may buy: a wall row among whole rows (``wall_block``)
that the chooser takes, given the wall rows of that page and nothing else. It then runs the
same rounds as every wall of the menu (``WallRounds._walls``: the bar, the dialog, the exact
drop of the counter), and ends once the storage that pays is below ``walls_until_fraction``
or cannot pay another wall; the other storage is the next call's.

Nothing to buy on any page: ``nothing_eligible``, with NO_WALL_LEFT when the list was seen
without a gap to its end (the page stood still RETURN_STILLS times) and every wall row in it,
if any, needs a higher town hall. The scheduler looks again after ``menu_retry_s`` then.
"""

import logging
from collections.abc import Mapping

from cocbot.supervisor import format_event
from cocbot.upgrade_menu_kinds import RETURN_STILLS
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import (
    GAP,
    MenuListing,
    full_rows,
    same_page,
    same_row,
    union_pages,
)
from cocbot.upgrade_menu_tap import entry_problem
from cocbot.upgrade_menu_vision import MenuPage, MenuRow
from cocbot.upgrade_menu_walls_run import WALL_UNREAD, Ended, Village, WallRounds, wall_block
from cocbot.upgrade_priority import MenuDecision
from cocbot.upgrade_result import UpgradeStatus

log = logging.getLogger("cocbot.upgrade")

# Pages looked at in one call at most. The walls lay on page 12 at town hall 19 (27.12.).
ONLY_PAGES = 40
NO_WALL_LEFT = "no wall left to upgrade"
OVER_TOWN_HALL = "wall_over_town_hall"


class WallsOnly(WallRounds):
    """The walls-only call of a ``MenuUpgrade`` (mixed into it), from its open menu."""

    _caps: Mapping[str, int | None]
    _decide_only: bool

    def _walls_only(self, before: Village) -> Ended:
        pages: list[MenuPage] = []
        stills, whys = 0, set()
        while len(pages) < ONLY_PAGES:
            page = self._page()
            stills = stills + 1 if pages and same_page(pages[-1], page) else 0
            pages.append(page)
            ended = stills >= RETURN_STILLS
            row, pay, rejected = self._only_pick(page, before, ended=ended)
            if row is not None and pay is not None:
                log.info(format_event("menu_walls_only", pages=len(pages), pay=pay))
                if self._decide_only:
                    return UpgradeStatus.SKIPPED, "decide_only: a wall"
                self._row = row
                return self._walls(row, pay, before)
            whys |= rejected
            if ended:
                break
            if self.tapper.remaining("menu_page") <= 0 and not self.tapper.more_pages():
                break
            outcome = self._swipe(forward=True)
            if not outcome.sent:
                log.info(format_event("menu_page_refused", why=outcome.why))
                break
        rows = [page.rows for page in pages]
        read = stills >= RETURN_STILLS and union_pages(rows).reason != GAP
        self._listing = MenuListing((), read, "walls")
        self._snapshot = self._decision = None
        left = whys - {OVER_TOWN_HALL}
        why = NO_WALL_LEFT if read and not left else f"no wall to buy ({', '.join(sorted(left))})"
        log.info(format_event("menu_walls_only", pages=len(pages), end=read, why=why))
        return UpgradeStatus.NOTHING_ELIGIBLE, why

    def _only_pick(
        self, page: MenuPage, before: Village, *, ended: bool
    ) -> tuple[MenuRow | None, str | None, set[str]]:
        """(the wall row of ``page`` to buy, the storage that pays, why the others are not).
        At the end of the list (``ended``) the walls may be its last rows."""
        whys = {"unread"} if any(row.reason == WALL_UNREAD for row in page.rows) else set()
        rows = tuple(row for row in full_rows(page.rows) if row.kind is RowKind.WALL)
        if not rows:
            return None, None, whys
        self._listing = MenuListing(rows, True, "walls")
        decision: MenuDecision = self._decide(self._listing, before)
        whys |= {why for _, why in decision.rejected}
        if decision.index is None:
            return None, None, whys
        row = rows[decision.index]
        whole = ended or wall_block(page) is not None
        if not whole or entry_problem(row) or sum(same_row(row, other) for other in rows) != 1:
            return None, None, whys | {"not on a whole page"}
        return row, decision.pay, whys

    def _only_done(self, first: MenuRow, pay: str, village: Village) -> str:
        """Why ``pay`` buys no further wall in this call ("" when it may)."""
        held, capacity = village.resources.get(pay), self._caps.get(pay)
        if held is None or not capacity or first.price is None:
            return f"{pay} is not known"
        if held / capacity < self._cfg.walls_until_fraction:
            return f"{pay} is below walls_until_fraction"
        if held - self._cfg.reserve(pay) < first.price:
            return f"{pay} does not hold another wall"
        return ""
