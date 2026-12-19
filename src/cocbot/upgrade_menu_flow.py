"""One upgrade of a building or hero chosen from the builder menu (design M1..M11).

Every input goes through ``MenuTapper`` (the menu, the dialog) or, to get home, through
``MenuHome`` (``UpgradeTapper``: wheel and grass). One call buys at most one thing:

M1  two looks at the plain village: the counters read alike, a free builder (walls: none).
M2  open the menu at the builder face; two looks must show the lit menu (builders tab).
M3  the builders tab reads what the village showed.
M4  read the list page by page (two equal looks each), swiping down until its end is
    proven (``union_pages``) or PAGE_BUDGET pages were read.
M5  ``UpgradeChooser.choose`` on the snapshot (``upgrade_menu_snapshot``): the decision
    is logged (``menu_decision``). With ``decide_only`` the call ends here. Nothing to
    buy (or an incomplete list): ``nothing_eligible``.
M6  swipe back until the chosen row is fully visible, M7 tap its name (a wall: then its
    bar's beige button of the paying resource, ``upgrade_menu_wall_flow``).
M8  the dialog passes its spec (``upgrade_dialog``: MENU_SPEC, HERO_SPEC, MENU_WALL_SPEC)
    on every look with one price; then the green confirm, once.
M9  verify: on the menu or the village (either HUD layout) the counter of the resource
    dropped by exactly the price and the builders by one (a wall: none), on two equal
    reads. Any other screen: capture ``menu_after_confirm``, ``stop_supervised``.
M10 close: the dialog's X, the menu's X, the zoom-out and the grass (``MenuHome``).
    Not the plain village at the end: ``not_home`` (no blind tap).

"New" rows (placement) and the town hall are not bought here: a decision for one of them
ends the call and stops the menu path for the run. A wall is bought only while ``walls``
and ``menu_walls`` (the wall path's limits leave room), even with no free builder.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_dialog import HERO_SPEC, MENU_SPEC, MENU_WALL_SPEC, check_dialog
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_listing import GAP, MenuListing, same_page, union_pages
from cocbot.upgrade_menu_snapshot import MenuSnapshot, snapshot
from cocbot.upgrade_menu_tap import MenuTapper, entry_problem
from cocbot.upgrade_menu_vision import MenuPage, MenuRow, is_builder_menu, read_page
from cocbot.upgrade_menu_wall_flow import tap_wall_button, wall_cap
from cocbot.upgrade_priority import MenuDecision, UpgradeChooser, too_expensive
from cocbot.upgrade_result import MenuResult, UpgradeStatus
from cocbot.upgrade_tap import KEY_INTERVAL_S, TOO_SOON, Outcome
from cocbot.upgrade_vision import selection

log = logging.getLogger("cocbot.upgrade")

# Pause between two looks that must agree.
LOOK_S = 0.5
# How long the menu or a dialog may take to show after its tap, in seconds.
OPEN_S = 5.0
# Pause after a swipe before the page is read (also the limiter's interval).
PAGE_SETTLE_S = KEY_INTERVAL_S
# Pages read to find the end of the list (the first one included).
PAGE_BUDGET = 8
# Looks at one page until two in a row agree.
PAGE_LOOKS = 3
# The kinds this routine buys.
BOUGHT = ("building", "hero", "wall")

# Reads the HUD counters of a frame in the layout of its screen (``read_hud``).
HudReader = Callable[[Frame, Screen], Mapping[str, int | None]]
# Reads the builders "F/T" of a frame in the layout of its screen (``read_builders``).
BuilderReader = Callable[[Frame, Screen], tuple[int, int] | None]
Capture = Callable[[Frame, str], None]


class _End(Exception):
    def __init__(self, status: UpgradeStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class Village:
    """What two alike looks at the village read before the menu opened."""

    builders: tuple[int, int]
    resources: Mapping[str, int | None]


class MenuUpgrade:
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
        walls: bool = True,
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
        self._walls = walls and cfg.menu_walls
        self._row: MenuRow | None = None
        self._decision: MenuDecision | None = None
        self._listing: MenuListing | None = None
        self._snapshot: MenuSnapshot | None = None
        self._price: int | None = None
        self._spent = 0

    # -- the call --------------------------------------------------------------------

    def run(self) -> MenuResult:
        try:
            status, reason = self._flow()
        except _End as end:
            status, reason = end.status, end.reason
        except UpgradeError as exc:
            # A budget or a forbidden point: nothing more of that kind, home as usual.
            status, reason = UpgradeStatus.ABORTED, " ".join(str(exc).split())
        # Home again only after the menu sent something: a call that sent nothing leaves
        # the village as it found it.
        if status not in (UpgradeStatus.STUCK, UpgradeStatus.DRY_RUN) and self.tapper.taps:
            status, reason = self._finish(status, reason)
        return self.result(status, reason)

    def result(self, status: UpgradeStatus, reason: str) -> MenuResult:
        """The result of this call as it stands (also for one a locked session ended)."""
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
            reason=reason,
            taps=taps,
            complete=self._listing.complete if self._listing else None,
            decided=self._decide_only and plan is not None,
            disable=bool(decision and decision.disable) or reason.startswith("menu_not_bought"),
            cheapest=too_expensive(snap, decision),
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
        if plan.kind not in BOUGHT:
            return UpgradeStatus.SKIPPED, f"menu_not_bought: {plan.kind} rows are not bought yet"
        if plan.kind == "wall" and not self._walls:
            return UpgradeStatus.NOTHING_ELIGIBLE, "a wall, but walls are off or at the wall limits"
        row = listing.rows[decision.index]
        if sum(1 for other in listing.rows if other.signature() == row.signature()) != 1:
            return UpgradeStatus.NOTHING_ELIGIBLE, "the chosen row looks like another row"
        self._row = row
        self._go_to(row)
        outcome = self.tapper.entry(row.signature())
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the entry tap was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        pay = decision.pay or plan.resource
        if plan.kind == "wall":
            ended = tap_wall_button(
                self.tapper, row, pay, sleep=self._sleep, clock=self._clock,
                capture=self._capture, wait_s=OPEN_S,
            )  # fmt: skip
            if ended is not None:
                return ended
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
        if builders[0] < 1 and not self._walls:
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
        """The page on screen, read alike on two looks in a row."""
        last: MenuPage | None = None
        for index in range(PAGE_LOOKS):
            if index:
                self._sleep(LOOK_S)
            frame = self.tapper.shot()
            page = read_page(frame)
            if page is None:
                screen = self.tapper.screen(frame)
                if screen is Screen.BUILDER_MENU:
                    raise _End(UpgradeStatus.ABORTED, "the menu is not lit")
                if screen is Screen.VILLAGE:
                    raise _End(UpgradeStatus.ABORTED, "the menu closed")
                self._stuck(frame, f"while reading the menu the screen is {screen.value}")
            assert page is not None
            if last is not None and same_page(last, page):
                return page
            last = page
        raise _End(UpgradeStatus.ABORTED, "the page was not read twice alike")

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
            pages.append(self._page().rows)
            listing = union_pages(pages)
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

    def _go_to(self, row: MenuRow) -> None:
        """Swipe back until ``row`` lies fully on the page, away from its edges."""
        previous: MenuPage | None = None
        for _ in range(PAGE_BUDGET):
            page = self._page()
            if any(
                not other.partial
                and other.signature() == row.signature()
                and not entry_problem(other)
                for other in page.rows
            ):
                return
            if previous is not None and same_page(previous, page):
                raise _End(UpgradeStatus.ABORTED, "the list did not move back")
            previous = page
            if self.tapper.remaining("menu_page") <= 0:
                raise _End(UpgradeStatus.ABORTED, "no swipe is left to go back to the row")
            outcome = self._swipe(forward=False)
            if not outcome.sent:
                raise _End(UpgradeStatus.ABORTED, f"a swipe back was withheld: {outcome.why}")
        raise _End(UpgradeStatus.ABORTED, "the chosen row was not found again")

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
        return self._verify(resource, held, before.builders[0], price, int(kind != "wall"))

    # -- M9 .. M10 -------------------------------------------------------------------

    def _verify(
        self, resource: str, held: int, free: int, price: int, taken: int
    ) -> tuple[UpgradeStatus, str]:
        """No input: the counter drops by exactly ``price`` and ``taken`` builders."""
        deadline = self._clock() + self._verify_s
        seen = "nothing"
        while self._clock() < deadline:
            self._sleep(LOOK_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is Screen.UPGRADE_DIALOG:
                seen = "the dialog stayed"
                continue
            if screen not in (Screen.BUILDER_MENU, Screen.VILLAGE):
                log.warning(format_event("menu_after_confirm", screen=screen.value))
                if self._capture is not None:
                    self._capture(frame, "menu_after_confirm")
                why = f"after the confirm the screen is {screen.value}"
                return UpgradeStatus.STOP_SUPERVISED, why
            first = self._paid(frame, screen, resource)
            self._sleep(LOOK_S)
            frame = self.tapper.shot()
            if self.tapper.screen(frame) is not screen:
                continue
            second = self._paid(frame, screen, resource)
            if first[0] is None or first[1] is None or first != second:
                seen = f"the {resource} counter or the builders were not read twice alike"
                continue
            value, builders = first
            if held - value == price and free - builders == taken:
                self._spent = price
                log.info(
                    format_event(
                        "menu_paid",
                        resource=resource,
                        price=price,
                        builders=builders,
                        **{resource: value},
                    )
                )
                return UpgradeStatus.DONE, ""
            seen = f"{resource} dropped by {held - value}, free builders {free} -> {builders}"
        return UpgradeStatus.UNVERIFIED, seen

    def _paid(self, frame: Frame, screen: Screen, resource: str) -> tuple[int | None, int | None]:
        builders = self._read_builders(frame, screen)
        return self._read_hud(frame, screen).get(resource), builders[0] if builders else None

    def _finish(self, status: UpgradeStatus, reason: str) -> tuple[UpgradeStatus, str]:
        """M10: back to the plain village; not_home (or the worse status) when not."""
        why = self.home.leave(self.tapper, OPEN_S + self._verify_s)
        if not why:
            return status, reason
        log.warning(format_event("menu_not_home", why=why))
        if self._capture is not None:
            self._capture(self.tapper.shot(), "menu_not_home")
        joined = f"{reason}; {why}" if reason else why
        if status in (UpgradeStatus.STOP_SUPERVISED, UpgradeStatus.UNVERIFIED):
            return status, joined
        return UpgradeStatus.NOT_HOME, joined

    def _stuck(self, frame: Frame, why: str) -> None:
        log.warning(format_event("menu_stuck", why=why))
        if self._capture is not None:
            self._capture(frame, "menu_stuck")
        raise _End(UpgradeStatus.STUCK, why)
