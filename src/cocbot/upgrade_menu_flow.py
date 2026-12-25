"""One upgrade of a building or hero chosen from the builder menu (design M1..M11).

Every input goes through ``MenuTapper`` (the menu, the dialog) or, to get home, through
``MenuHome`` (``UpgradeTapper``: wheel and grass). One call buys at most one thing:

M1  two looks at the plain village: the counters read alike, a free builder (walls: none).
M2  open the menu at the builder face; two looks must show the lit menu (builders tab).
M3  the builders tab reads what the village showed.
M4  read the list page by page (two looks in a row alike of at most PAGE_LOOKS; else
    the looks go to ``dump``), swiping down until its end is proven (``union_pages``)
    or PAGE_BUDGET pages were read.
M5  ``UpgradeChooser.choose`` on the snapshot (``upgrade_menu_snapshot``): the decision
    is logged (``menu_decision``). With ``decide_only`` the call ends here. Nothing to
    buy (or an incomplete list): ``nothing_eligible``.
M6  swipe back until the chosen row is fully visible (a swipe back that left the list
    where it was is sent once more after BACK_RETRY_S), M7 tap its name (a wall: the
    walls of the call, ``upgrade_menu_walls_run``: rings, then its bar's beige button of
    the paying resource, ``upgrade_menu_wall_flow``, M8 and M9 for each wall).
M8  the dialog passes its spec (``upgrade_dialog``: MENU_SPEC, HERO_SPEC, MENU_WALL_SPEC)
    on every look with one price; then the green confirm, once.
M9  verify: on the menu or the village (either HUD layout) the counter of the resource
    dropped by exactly the price and the builders by one (a wall: none), on two equal
    reads. Any other screen: capture ``menu_after_confirm``, ``stop_supervised``.
M10 close: the dialog's X, the menu's X, the zoom-out and the grass (``MenuHome``).
    Not the plain village at the end: ``not_home`` (no blind tap); a disconnect, system
    dialog or popup before any commit or selection: a free abort (``MenuFinish``, 22.12.).

A FREE "New" row is placed instead of M8/M9 (``upgrade_menu_place``). Paid "New" rows and
the town hall are not bought here: a decision for one ends the call and stops the menu
path for the run. Walls only while ``walls`` (the scheduler's wall budget) is above 0 and
the menu's walls are on; a building or hero only while ``buildings`` (the limits).
"""

import logging
from collections.abc import Callable, Mapping

from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_dialog import HERO_SPEC, MENU_SPEC, MENU_WALL_SPEC, check_dialog
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_dump import MenuDump
from cocbot.upgrade_menu_home import COMMITS, MenuFinish, MenuHome
from cocbot.upgrade_menu_listing import GAP, MenuListing, same_page, same_row, union_pages
from cocbot.upgrade_menu_place import FreePlacement
from cocbot.upgrade_menu_snapshot import MenuSnapshot, snapshot
from cocbot.upgrade_menu_tap import MenuTapper, entry_problem
from cocbot.upgrade_menu_verify import LOOK_S, BuilderReader, Capture, HudReader
from cocbot.upgrade_menu_vision import MenuPage, MenuRow, is_builder_menu, read_page
from cocbot.upgrade_menu_wall_flow import wall_cap
from cocbot.upgrade_menu_walls_run import PAGE_UNREAD, Village, WallRounds
from cocbot.upgrade_menu_walls_run import MenuEnd as _End
from cocbot.upgrade_priority import MenuDecision, UpgradeChooser, is_free_row, too_expensive
from cocbot.upgrade_result import MenuResult, UpgradeStatus
from cocbot.upgrade_tap import KEY_INTERVAL_S, TOO_SOON, Outcome
from cocbot.upgrade_vision import selection

log = logging.getLogger("cocbot.upgrade")

# How long the menu or a dialog may take to show after its tap, in seconds.
OPEN_S = 5.0
# Pause after a swipe before the page is read (also the limiter's interval).
PAGE_SETTLE_S = KEY_INTERVAL_S
# Pages read to find the end of the list (the first one included): the 27 rows of live
# 22.12. take six, and two more prove their end (``END_STILLS``). Live the game swallows
# swipes: three calls read their end on page 10 of 10, the fourth ended before it (run 93).
# As many pages at most are looked at on the way back.
PAGE_BUDGET = 14
# Reads more of a page that does not join the ones before it (GAP), before the list is given
# up: a light passing over one row leaves it unread for a moment, and the call would wait 15
# minutes for the next one (live 22.12., run 94: the seven calls before read the same list).
GAP_LOOKS = 3
# The wait before a swipe back that left the list where it was is sent once more (live
# 21.12., run 54: it panned the village behind the panel instead; no cause was found).
BACK_RETRY_S = 2.0
# Looks at one page until two in a row agree (the town hall's glow, 19.12.: 2 of 8 looks
# read its row apart, so three looks often held no two alike).
PAGE_LOOKS = 5
# The kinds this routine buys.
BOUGHT = ("building", "hero", "wall")


class MenuUpgrade(WallRounds, FreePlacement, MenuFinish):
    def __init__(
        self,
        cfg: MenuConfig,
        chooser: UpgradeChooser,
        tapper: MenuTapper,
        home: MenuHome,
        *,
        read_hud: HudReader,
        read_builders: BuilderReader,
        storage_caps: Mapping[str, int | None],
        town_hall_level: int,
        decide_only: bool,
        live: bool,
        after_tap_s: float,
        verify_s: float,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        capture: Capture | None = None,
        walls: int = 1,
        dump: MenuDump | None = None,
        buildings: bool = True,
    ) -> None:
        self._cfg = cfg
        self._chooser = chooser
        self.tapper = tapper
        self.home = home
        self._read_hud = read_hud
        self._read_builders = read_builders
        self._caps = dict(storage_caps)
        self._th = town_hall_level
        self._decide_only = decide_only
        self._live = live
        self._after_tap_s = after_tap_s
        self._verify_s = verify_s
        self._sleep = sleep
        self._clock = clock
        self._capture = capture
        # The most walls this call may buy (0: none), and whether a building may be.
        self._wall_budget = int(walls) if cfg.walls else 0
        self._buildings = buildings
        self._walls_bought = 0
        self._rings_used = 0
        # Walls of the rows whose "Okay" went out; whether rows are given up in this call.
        self._row_walls = 0
        self._rows_off = False
        self._open_s = OPEN_S
        self._dump = dump
        self._row: MenuRow | None = None
        self._looks: list[tuple[str, Frame]] = []
        self._decision: MenuDecision | None = None
        self._listing: MenuListing | None = None
        self._snapshot: MenuSnapshot | None = None
        self._price: int | None = None
        self._spent = 0
        self._builders: int | None = None
        self._error = False
        self._away = False
        self._overlay = False

    # -- the call --------------------------------------------------------------------

    def run(self) -> MenuResult:
        try:
            status, reason = self._flow()
        except _End as end:
            status, reason = end.status, end.reason
        except UpgradeError as exc:
            # A budget or a forbidden point: nothing more of that kind, home as usual.
            status, reason = UpgradeStatus.ABORTED, " ".join(str(exc).split())
            self._error = True
        # Home again only after the menu sent something: a call that sent nothing leaves
        # the village as it found it.
        if status not in (UpgradeStatus.STUCK, UpgradeStatus.DRY_RUN) and self.tapper.taps:
            status, reason = self._finish(status, reason)
        # Aborted at home (else not_home) with nothing bought or confirmed: a free abort.
        free = status is UpgradeStatus.ABORTED and not self._error and not self._spent
        return self.result(status, reason, free)

    def result(self, status: UpgradeStatus, reason: str, free: bool = False) -> MenuResult:
        """The result of this call as it stands (also for one a locked session ended);
        ``free``: an abort at home that may be tried again later."""
        taps = tuple(f"menu_{r.kind.removeprefix('menu_')}" for r in self.tapper.taps)
        taps += tuple(f"menu_{r.kind}" for r in self.home.tapper.taps)
        snap, decision = self._snapshot, self._decision
        plan = None
        if snap is not None and decision is not None and decision.index is not None:
            plan = snap.rows[decision.index]
        result = MenuResult(
            status,
            item=decision.item if decision else None,
            kind=plan.kind if plan else None,
            resource=(decision.pay or plan.resource) if plan and decision else None,
            price=self._price,
            spent=self._spent,
            builders=self._builders,
            reason=reason,
            taps=taps,
            complete=self._listing.complete if self._listing else None,
            decided=self._decide_only and plan is not None,
            disable=bool(decision and decision.disable) or reason.startswith("menu_not_bought"),
            cheapest=too_expensive(snap, decision),
            free_abort=free and not COMMITS & set(taps),
            away=self._away,
            overlay=self._overlay,
            danger=self._error,
            walls=self._walls_bought,
            rings=self._rings_used,
            row_walls=self._row_walls,
        )
        log.info(
            format_event(
                "menu_end",
                status=status.value,
                item=result.item or "-",
                price=result.price if result.price is not None else "-",
                spent=result.spent,
                taps=len(taps),
                reason=reason or "-",
            )
        )
        return result

    def _flow(self) -> tuple[UpgradeStatus, str]:
        before = self._village()
        outcome = self.tapper.open_menu()
        if not outcome.sent:
            return UpgradeStatus.SKIPPED, f"the menu was not opened: {outcome.why}"
        if not self._live:
            return UpgradeStatus.DRY_RUN, "dry run: the first tap was logged"
        self._sleep(self._after_tap_s)
        frame = self._wait(Screen.BUILDER_MENU, "the menu did not open")
        tab = self._read_builders(frame, Screen.BUILDER_MENU)
        if tab != before.builders:
            why = f"the builders tab reads {tab}, the village {before.builders}"
            return UpgradeStatus.SKIPPED, why
        listing = self._read_list()
        decision = self._decide(listing, before)
        if decision.index is None:
            if decision.disable:
                return UpgradeStatus.SKIPPED, decision.reason
            why = decision.reason if listing.complete else f"list {listing.reason}"
            return UpgradeStatus.NOTHING_ELIGIBLE, why
        assert self._snapshot is not None
        plan = self._snapshot.rows[decision.index]
        if self._decide_only:
            return UpgradeStatus.SKIPPED, f"decide_only: {decision.reason}"
        free = self._cfg.new_free and is_free_row(plan.kind, plan.resource, decision.item)
        if plan.kind not in BOUGHT and not free:
            return UpgradeStatus.SKIPPED, f"menu_not_bought: {plan.kind} rows are not bought yet"
        if plan.kind == "wall" and self._wall_budget <= 0:
            return UpgradeStatus.NOTHING_ELIGIBLE, "a wall, but walls are off or at the wall limits"
        if plan.kind != "wall" and not self._buildings and not free:
            return UpgradeStatus.NOTHING_ELIGIBLE, "the menu's purchase limits are reached"
        row = listing.rows[decision.index]
        if sum(1 for other in listing.rows if same_row(other, row)) != 1:
            return UpgradeStatus.NOTHING_ELIGIBLE, "the chosen row looks like another row"
        self._row = row
        shown = self._go_to(row)
        if free:
            return self._place_free(shown)
        pay = decision.pay or plan.resource
        if plan.kind == "wall":
            return self._walls(shown, pay, before)
        outcome = self.tapper.entry(shown.signature())
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the entry tap was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        return self._on_dialog(row, plan.kind, pay, before)

    # -- M1 .. M5 --------------------------------------------------------------------

    def _village(self) -> Village:
        reads = []
        for index in range(2):
            if index:
                self._sleep(LOOK_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            why = ""
            if screen is not Screen.VILLAGE:
                why = f"the screen is {screen.value}"
                self._away = True
            elif is_dimmed(frame) is not False:
                why = "the frame is dimmed"
            elif selection(frame):
                why = "a building is selected"
            if why:
                raise _End(UpgradeStatus.SKIPPED, why)
            reads.append((self._read_builders(frame, screen), self._read_hud(frame, screen)))
        (builders, values), (builders_b, values_b) = reads
        if builders is None or builders != builders_b:
            raise _End(UpgradeStatus.SKIPPED, "the builder counter was not read twice alike")
        if builders[0] < 1 and not self._wall_budget:
            raise _End(UpgradeStatus.SKIPPED, "no free builder")
        alike = {name: v if v == values_b.get(name) else None for name, v in values.items()}
        return Village(builders, alike)

    def _wait(self, screen: Screen, why: str) -> Frame:
        """The first frame showing ``screen`` (the menu: lit, its builders tab) within
        OPEN_S; ``_End`` otherwise (aborted on the screen the tap left, else stuck)."""
        deadline = self._clock() + OPEN_S
        while True:
            frame = self.tapper.shot()
            shown = self.tapper.screen(frame)
            if shown is screen and (screen is not Screen.BUILDER_MENU or is_builder_menu(frame)):
                return frame
            if self._clock() >= deadline:
                break
            self._sleep(LOOK_S)
        if shown in (Screen.VILLAGE, Screen.BUILDER_MENU):
            raise _End(UpgradeStatus.ABORTED, f"{why} (the screen is {shown.value})")
        self._stuck(frame, f"{why}: the screen is {shown.value}")
        raise AssertionError  # pragma: no cover - _stuck raises

    def _page(self) -> MenuPage:
        """The page on screen, read alike on two looks in a row (else ``dump``)."""
        last: MenuPage | None = None
        looks: list[tuple[str, Frame]] = []
        for index in range(PAGE_LOOKS):
            if index:
                self._sleep(LOOK_S)
            frame = self.tapper.shot()
            looks.append((f"menu_look{index + 1}", frame))
            page = read_page(frame)
            if page is None:
                if self.home.answered(self.tapper):
                    return self._page()
                screen = self.tapper.screen(frame)
                if screen is Screen.BUILDER_MENU:
                    raise _End(UpgradeStatus.ABORTED, "the menu is not lit")
                if screen is Screen.VILLAGE:
                    raise _End(UpgradeStatus.ABORTED, "the menu closed")
                self._stuck(frame, f"while reading the menu the screen is {screen.value}")
            assert page is not None
            if last is not None and same_page(last, page):
                self._looks = looks
                return page
            last = page
        if self._dump is not None:
            self._dump(looks)
        raise _End(UpgradeStatus.ABORTED, PAGE_UNREAD)

    def _swipe(self, *, forward: bool) -> Outcome:
        outcome = self.tapper.page(forward=forward)
        if outcome.why == TOO_SOON:
            self._sleep(KEY_INTERVAL_S)
            outcome = self.tapper.page(forward=forward)
        if outcome.sent:
            self._sleep(PAGE_SETTLE_S)
        return outcome

    def _read_list(self) -> MenuListing:
        pages: list[tuple[MenuRow, ...]] = []
        listing = union_pages(pages)
        for number in range(PAGE_BUDGET):
            before = self._looks[-1:]
            pages.append(self._page().rows)
            listing = union_pages(pages)
            for _ in range(GAP_LOOKS):
                if listing.reason != GAP:
                    break
                self._sleep(PAGE_SETTLE_S)
                pages[-1] = self._page().rows
                listing = union_pages(pages)
            if listing.reason == GAP and self._capture is not None:
                for _, frame in before + self._looks[-1:]:
                    self._capture(frame, "menu_gap")
            if listing.complete or listing.reason == GAP or number == PAGE_BUDGET - 1:
                break
            if self.tapper.remaining("menu_page") <= 0:
                log.info(format_event("menu_page_refused", why="no swipe left in the budget"))
                break
            outcome = self._swipe(forward=True)
            if not outcome.sent:
                log.info(format_event("menu_page_refused", why=outcome.why))
                break
        self._listing = listing
        log.info(
            format_event(
                "menu_listing", rows=len(listing.rows), pages=len(pages), end=listing.reason
            )
        )
        return listing

    def _decide(self, listing: MenuListing, before: Village) -> MenuDecision:
        snap = snapshot(
            listing,
            resources=before.resources,
            storage_caps=self._caps,
            builders=before.builders,
            town_hall_level=self._th,
            walls_allowed=self._wall_budget > 0,
            buildings_allowed=self._buildings,
        )
        decision = self._chooser.choose(snap)
        self._snapshot, self._decision = snap, decision
        plan = snap.rows[decision.index] if decision.index is not None else None
        log.info(
            format_event(
                "menu_decision",
                item=decision.item or "-",
                index=decision.index if decision.index is not None else "-",
                kind=plan.kind if plan else "-",
                count=plan.count if plan and plan.count is not None else "-",
                level=plan.target_level if plan and plan.target_level is not None else "-",
                price=plan.price if plan and plan.price is not None else "-",
                resource=plan.resource if plan else "-",
                complete=listing.complete,
                decide_only=self._decide_only,
                reason=decision.reason,
            )
        )
        rejected = " ".join(f"{index}:{why}" for index, why in decision.rejected)
        log.debug(format_event("menu_rejected", rows=rejected or "-"))
        return decision

    # -- M6 .. M8 --------------------------------------------------------------------

    def _go_to(self, row: MenuRow) -> MenuRow:
        """Swipe back until ``row`` lies fully on the page, away from its edges; the row
        as this page reads it (``same_row``; the dialog checks ``row`` itself)."""
        previous: MenuPage | None = None
        seen: list[tuple[str, Frame]] = []
        retried = False
        for number in range(PAGE_BUDGET):
            page = self._page()
            seen += [(f"back{number + 1}_{label}", frame) for label, frame in self._looks]
            shown = [other for other in page.rows if not other.partial and same_row(other, row)]
            if len(shown) > 1:
                self._miss(row, seen, "two rows on the page look like the chosen row")
            if shown and not entry_problem(shown[0]):
                return shown[0]
            if previous is not None and same_page(previous, page):
                if retried:
                    self._miss(row, seen, "the list did not move back")
                # Once per call; the swipe checks the page on frames A and B again.
                retried = True
                log.info(format_event("menu_back_retry", wait_s=BACK_RETRY_S))
                self._sleep(BACK_RETRY_S)
            previous = page
            if self.tapper.remaining("menu_page") <= 0:
                raise _End(UpgradeStatus.ABORTED, "no swipe is left to go back to the row")
            outcome = self._swipe(forward=False)
            if not outcome.sent:
                raise _End(UpgradeStatus.ABORTED, f"a swipe back was withheld: {outcome.why}")
        self._miss(row, seen, "the chosen row was not found again")
        raise AssertionError  # pragma: no cover - _miss raises

    def _miss(self, row: MenuRow, looks: list[tuple[str, Frame]], why: str) -> None:
        """End the call: the chosen row was not found on the way back (its looks dumped)."""
        sig = ":".join(str(getattr(v, "value", v)) for v in row.signature())
        log.info(format_event("menu_row_missed", row=sig, looks=len(looks), why=why))
        if self._dump is not None:
            self._dump(looks)
        raise _End(UpgradeStatus.ABORTED, why)

    def _on_dialog(
        self, row: MenuRow, kind: str, resource: str, before: Village
    ) -> tuple[UpgradeStatus, str]:
        spec = {"hero": HERO_SPEC, "wall": MENU_WALL_SPEC}.get(kind, MENU_SPEC)
        held = before.resources.get(resource)
        storage = None if held is None else held - self._cfg.reserve(resource)

        def verdict(frame: Frame):
            return check_dialog(
                frame,
                spec,
                resource=resource,
                storage=storage,
                name_id=row.name_id,
                level=row.badge,
                list_price=row.price,
                sale=row.sale,
                cost_cap=wall_cap(row) if kind == "wall" else None,
            )

        frame = self._wait(Screen.UPGRADE_DIALOG, "the dialog did not open")
        prices = set()
        for index in range(spec.looks):
            if index:
                self._sleep(LOOK_S)
                frame = self.tapper.shot()
            result = verdict(frame)
            if not result.ok:
                if self._capture is not None:
                    self._capture(frame, f"menu_dialog_{result.reason}")
                if kind != "wall" and self._decision is not None and self._decision.item:
                    self._chooser.refuse_row(self._decision.item, row.badge)
                return UpgradeStatus.ABORTED, f"dialog check {result.reason}"
            prices.add(result.price)
        if len(prices) != 1:
            return UpgradeStatus.ABORTED, "the dialog price changed between the looks"
        price = prices.pop()
        assert price is not None and held is not None
        self._price = price

        def same(frame: Frame) -> str:
            again = verdict(frame)
            if not again.ok:
                return f"dialog check {again.reason}"
            return "" if again.price == price else f"the price changed to {again.price}"

        outcome = self.tapper.confirm(same)
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the confirm was withheld: {outcome.why}"
        log.info(format_event("menu_confirmed", item=row.name_id, price=price, resource=resource))
        status, why, builders = self._prove(
            resource=resource, held=held, free=before.builders[0], price=price,
            taken=int(kind != "wall"), walls=int(kind == "wall"),
        )  # fmt: skip
        if status is UpgradeStatus.DONE:
            self._spent, self._builders = price, builders
        return status, why
