"""One lab research chosen from the builder menu's lab tab (design R1..R9).

The menu is opened and closed as the builder-menu routine does it (``MenuTapper``,
``MenuHome``); the lab tab is driven through ``ResearchTapper``. One call starts at most
one research and, in this version, pays for none:

R1  two looks at the plain village: nothing selected, the counters read alike, and at
    least one research storage (elixir, dark elixir) ``min_fill`` full; else nothing
    is sent (``skipped``).
R2  open the menu at the builder face; wait for its lit panel (any tab).
R3  read the lab's counter on its tab twice alike: "0/1" (busy) or "1/2" (busy, and the
    Goblin Researcher of an event is there, who takes gems) ends the call
    (``skipped``, ``lab_busy``) and the menu is closed.
R4  tap the lab tab unless it is shown (never the forge's: it is only recognised);
    wait for "Army Upgrades".
R5  read the list page by page (two looks alike per page, else the looks are dumped)
    until its end is proven (``research_choose``); rows whose unit the whitelist does
    not read are saved once per process (full frames, ``captures/``) to cut their names.
R6  choose (``choose_research``); nothing: ``nothing_eligible``.
R7  swipe back to the chosen row, tap its name once.
R8  the research dialog (``research_confirm``, D1..D7): checked on two looks (the
    unit's title at the badge's level, the green "Confirm" with the elixir or dark elixir
    icon and the row's exact price, no gem), then ``dry_run`` logs
    ``research_would_confirm`` and taps its X; else the green confirm once, never again
    (the button turns into "Finish Now" with gems), the title "Upgrading ..." and/or the
    counter's drop on the lab tab prove it (``research_paid``, ``done``), then its X. No
    dialog: its looks are dumped and saved (``research_next_<screen>``), ``dry_run`` or
    ``aborted``. The Hammer of Spells or Book (magic items) are never tapped.
R9  home: on the lab or forge tab the builders tab is tapped, then ``MenuHome`` closes the
    menu and clears a selection. After the row's tap nothing is sent on a screen other
    than the menu's tabs and the village: the call ends ``not_home`` and the supervisor
    takes over.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.dimming import is_dimmed
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame
from cocbot.research_choose import (
    ResearchDecision,
    ResearchListing,
    choose_research,
    full_storages,
    research_listing,
)
from cocbot.research_config import ResearchConfig
from cocbot.research_confirm import TAB_SCREENS, ConfirmReport, ResearchConfirm
from cocbot.research_layout import BUILDERS, LAB
from cocbot.research_tap import ResearchTapper
from cocbot.research_vision import ResearchPage, read_lab, read_research_page, shown_tab
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_dump import MenuDump
from cocbot.upgrade_menu_home import REST_S, MenuHome
from cocbot.upgrade_menu_listing import GAP, same_page, same_row
from cocbot.upgrade_menu_tap import MenuTapper, entry_problem
from cocbot.upgrade_menu_verify import LOOK_S, Capture, HudReader
from cocbot.upgrade_menu_vision import MenuPage, MenuRow
from cocbot.upgrade_result import UpgradeStatus
from cocbot.upgrade_tap import KEY_INTERVAL_S, TOO_SOON, Outcome
from cocbot.upgrade_vision import selection

log = logging.getLogger("cocbot.research")

OPEN_S = 5.0
PAGE_SETTLE_S = KEY_INTERVAL_S
PAGE_BUDGET = 8
PAGE_LOOKS = 5
# How long the way home may take.
LEAVE_S = 15.0
# The screens ``MenuHome`` closes on the way home after the row's tap.
HOME_SCREENS = (Screen.VILLAGE, Screen.BUILDER_MENU)
# Rows of unknown units are saved once per process (full frames, to cut their names).
_unknown_saved: list[bool] = []


@dataclass(frozen=True)
class ResearchResult:
    status: UpgradeStatus
    item: str | None = None
    pay: str | None = None
    price: int | None = None
    # The lab's counter "F/T" (None: not read).
    lab: tuple[int, int] | None = None
    reason: str = ""
    taps: tuple[str, ...] = ()
    complete: bool | None = None
    # The chosen row was tapped and the screen it opened was looked at.
    probed: bool = False
    next_screen: str | None = None
    # The green confirm was sent (once); the research was seen started or paid.
    confirmed: bool = False
    paid: bool = False
    # Aborted before the row's tap, back home: may be tried again later.
    free_abort: bool = False

    @property
    def lab_busy(self) -> bool:
        return self.lab is not None and lab_taken(*self.lab)


def lab_taken(free: int, total: int) -> bool:
    """No research can start without gems. The second place of an event is the Goblin
    Researcher's: he is there while the lab works, wants a gem on top of the price (live
    24.12.: "1/2") and is never hired."""
    return free < max(total, 1)


class _End(Exception):
    def __init__(self, status: UpgradeStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class ResearchCall:
    def __init__(
        self,
        cfg: ResearchConfig,
        menu: MenuTapper,
        lab: ResearchTapper,
        home: MenuHome,
        *,
        read_hud: HudReader,
        storage_caps: Mapping[str, int | None],
        live: bool,
        after_tap_s: float,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        capture: Capture | None = None,
        dump: MenuDump | None = None,
    ) -> None:
        self._cfg = cfg
        self.menu = menu
        self.lab = lab
        self.home = home
        self._read_hud = read_hud
        self._caps = dict(storage_caps)
        self._live = live
        self._after_tap_s = after_tap_s
        self._sleep = sleep
        self._clock = clock
        self._capture = capture
        self._dump = dump
        self._lab: tuple[int, int] | None = None
        self._listing: ResearchListing | None = None
        self._decision: ResearchDecision | None = None
        self._row: MenuRow | None = None
        self._entered = False
        self._confirm = ConfirmReport()
        self._looks: list[tuple[str, Frame]] = []
        self._error = False

    # -- the call --------------------------------------------------------------------

    def run(self) -> ResearchResult:
        try:
            status, reason = self._flow()
        except _End as end:
            status, reason = end.status, end.reason
        except UpgradeError as exc:
            status, reason = UpgradeStatus.ABORTED, " ".join(str(exc).split())
            self._error = True
        if self._live and self.menu.taps and status is not UpgradeStatus.STUCK:
            status, reason = self._finish(status, reason)
        return self._result(status, reason)

    def _result(self, status: UpgradeStatus, reason: str) -> ResearchResult:
        named = [(r, f"menu_{r.kind.removeprefix('menu_')}") for r in self.menu.taps]
        named += [(r, r.kind) for r in self.lab.taps]
        named += [(r, f"menu_{r.kind}") for r in self.home.tapper.taps]
        # In the order they were sent (``sorted`` keeps the order of equal times).
        taps = tuple(name for _, name in sorted(named, key=lambda pair: pair[0].at))
        decision, row = self._decision, self._row
        free = status is UpgradeStatus.ABORTED and not self._error and not self._entered
        result = ResearchResult(
            status,
            item=decision.item if decision else None,
            pay=decision.pay if decision else None,
            price=row.price if row else None,
            lab=self._lab,
            reason=reason,
            taps=taps,
            complete=self._listing.complete if self._listing else None,
            probed=self._confirm.next_screen is not None,
            next_screen=self._confirm.next_screen,
            confirmed=self._confirm.confirmed,
            paid=self._confirm.started or self._confirm.paid,
            free_abort=free,
        )
        log.info(
            format_event(
                "research_end",
                status=status.value,
                item=result.item or "-",
                price=result.price if result.price is not None else "-",
                lab="/".join(map(str, self._lab)) if self._lab else "-",
                taps=len(taps),
                reason=reason or "-",
            )
        )
        return result

    def _flow(self) -> tuple[UpgradeStatus, str]:
        resources = self._village()
        full = full_storages(resources, self._caps, self._cfg.min_fill)
        if not full:
            why = f"no research storage is {self._cfg.min_fill:.0%} full"
            return UpgradeStatus.SKIPPED, why
        outcome = self.menu.open_menu()
        if not outcome.sent:
            return UpgradeStatus.SKIPPED, f"the menu was not opened: {outcome.why}"
        if not self._live:
            return UpgradeStatus.DRY_RUN, "dry run: the first tap was logged"
        self._sleep(self._after_tap_s)
        frame = self._wait_panel()
        self._lab = self._lab_count(frame)
        if lab_taken(*self._lab):
            return UpgradeStatus.SKIPPED, f"lab_busy: the lab reads {self._lab[0]}/{self._lab[1]}"
        if shown_tab(self.lab.shot()) != LAB:
            self._open_lab()
        listing = self._read_list()
        decision = self._decide(listing, resources)
        if decision.index is None:
            return UpgradeStatus.NOTHING_ELIGIBLE, decision.reason
        row = listing.rows[decision.index]
        if sum(1 for other in listing.rows if same_row(other, row)) != 1:
            return UpgradeStatus.NOTHING_ELIGIBLE, "the chosen row looks like another row"
        self._row = row
        shown = self._go_to(row)
        outcome = self.lab.entry(shown.signature())
        if not outcome.sent:
            return UpgradeStatus.ABORTED, f"the row's tap was withheld: {outcome.why}"
        self._entered = True
        self._sleep(self._after_tap_s)
        return self._after_entry(row, resources)

    # -- R1 .. R4 --------------------------------------------------------------------

    def _village(self) -> dict[str, int | None]:
        reads = []
        for index in range(2):
            if index:
                self._sleep(LOOK_S)
            frame = self.menu.shot()
            screen = self.menu.screen(frame)
            why = ""
            if screen is not Screen.VILLAGE:
                why = f"the screen is {screen.value}"
            elif is_dimmed(frame) is not False:
                why = "the frame is dimmed"
            elif selection(frame):
                why = "a building is selected"
            if why:
                raise _End(UpgradeStatus.SKIPPED, why)
            reads.append(self._read_hud(frame, screen))
        first, second = reads
        return {name: v if v == second.get(name) else None for name, v in first.items()}

    def _wait_panel(self) -> Frame:
        """The first frame of the open, lit panel (any tab) within OPEN_S."""
        deadline = self._clock() + OPEN_S
        while True:
            frame = self.menu.shot()
            if shown_tab(frame) is not None:
                return frame
            if self._clock() >= deadline:
                break
            self._sleep(LOOK_S)
        screen = self.menu.screen(frame)
        if screen in (Screen.VILLAGE, Screen.BUILDER_MENU):
            why = f"the menu did not open (the screen is {screen.value})"
            raise _End(UpgradeStatus.ABORTED, why)
        self._stuck(frame, f"the menu did not open: the screen is {screen.value}")
        raise AssertionError  # pragma: no cover - _stuck raises

    def _lab_count(self, frame: Frame) -> tuple[int, int]:
        """The lab's "F/T", read alike on two looks in a row."""
        last = read_lab(frame)
        for _ in range(PAGE_LOOKS):
            self._sleep(LOOK_S)
            lab = read_lab(self.menu.shot())
            if lab is not None and lab == last:
                return lab
            last = lab
        raise _End(UpgradeStatus.ABORTED, "the lab's counter was not read twice alike")

    def _open_lab(self) -> None:
        outcome = self.lab.tab(LAB)
        if not outcome.sent:
            raise _End(UpgradeStatus.ABORTED, f"the lab tab's tap was withheld: {outcome.why}")
        self._sleep(self._after_tap_s)
        deadline = self._clock() + OPEN_S
        while read_research_page(self.lab.shot()) is None:
            if self._clock() >= deadline:
                raise _End(UpgradeStatus.ABORTED, "the lab tab did not open")
            self._sleep(LOOK_S)

    # -- R5 .. R6 --------------------------------------------------------------------

    def _page(self) -> ResearchPage:
        """The lab's page on screen, read alike on two looks in a row (else ``dump``)."""
        last: ResearchPage | None = None
        looks: list[tuple[str, Frame]] = []
        for index in range(PAGE_LOOKS):
            if index:
                self._sleep(LOOK_S)
            frame = self.lab.shot()
            looks.append((f"lab_look{index + 1}", frame))
            page = read_research_page(frame)
            if page is None:
                raise _End(UpgradeStatus.ABORTED, "the lab tab is not shown")
            if last is not None and same_page(_menu(last), _menu(page)):
                self._looks = looks
                return page
            last = page
        if self._dump is not None:
            self._dump(looks)
        raise _End(UpgradeStatus.ABORTED, "the lab's page was not read twice alike")

    def _swipe(self, *, forward: bool) -> Outcome:
        outcome = self.lab.page(forward=forward)
        if outcome.why == TOO_SOON:
            self._sleep(KEY_INTERVAL_S)
            outcome = self.lab.page(forward=forward)
        if outcome.sent:
            self._sleep(PAGE_SETTLE_S)
        return outcome

    def _read_list(self) -> ResearchListing:
        pages: list[ResearchPage] = []
        frames: list[tuple[str, Frame]] = []
        listing = research_listing(pages)
        for number in range(PAGE_BUDGET):
            pages.append(self._page())
            frames.append((f"research_unknown_p{number + 1}", self._looks[-1][1]))
            listing = research_listing(pages)
            if listing.complete or listing.reason == GAP or number == PAGE_BUDGET - 1:
                break
            if self.lab.remaining("lab_page") <= 0:
                break
            outcome = self._swipe(forward=True)
            if not outcome.sent:
                log.info(format_event("lab_page_refused", why=outcome.why))
                break
        self._listing = listing
        unknown = [row for row in listing.rows if row.name_id is None]
        log.info(
            format_event(
                "research_listing",
                rows=len(listing.rows),
                unknown=len(unknown),
                pages=len(pages),
                end=listing.reason,
            )
        )
        if unknown and self._capture is not None and not _unknown_saved:
            _unknown_saved.append(True)
            for label, frame in frames:
                self._capture(frame, label)
        return listing

    def _decide(
        self, listing: ResearchListing, resources: Mapping[str, int | None]
    ) -> ResearchDecision:
        decision = choose_research(listing, self._cfg, resources, self._caps)
        self._decision = decision
        row = listing.rows[decision.index] if decision.index is not None else None
        log.info(
            format_event(
                "research_decision",
                item=decision.item or "-",
                level=row.badge if row and row.badge is not None else "-",
                price=row.price if row and row.price is not None else "-",
                pay=decision.pay or "-",
                complete=listing.complete,
                reason=decision.reason,
            )
        )
        rejected = " ".join(f"{index}:{why}" for index, why in decision.rejected)
        log.debug(format_event("research_rejected", rows=rejected or "-"))
        return decision

    # -- R7 .. R8 --------------------------------------------------------------------

    def _go_to(self, row: MenuRow) -> MenuRow:
        """Swipe back until ``row`` lies on the page with a margin to its edges."""
        previous: ResearchPage | None = None
        seen: list[tuple[str, Frame]] = []
        for number in range(PAGE_BUDGET):
            page = self._page()
            seen += [(f"back{number + 1}_{label}", frame) for label, frame in self._looks]
            shown = [other for other in page.rows if not other.partial and same_row(other, row)]
            if len(shown) > 1:
                self._miss(seen, "two rows on the page look like the chosen row")
            if shown and not entry_problem(shown[0]):
                return shown[0]
            if previous is not None and same_page(_menu(previous), _menu(page)):
                self._miss(seen, "the list did not move back")
            previous = page
            if self.lab.remaining("lab_page") <= 0:
                raise _End(UpgradeStatus.ABORTED, "no swipe is left to go back to the row")
            outcome = self._swipe(forward=False)
            if not outcome.sent:
                raise _End(UpgradeStatus.ABORTED, f"a swipe back was withheld: {outcome.why}")
        self._miss(seen, "the chosen row was not found again")
        raise AssertionError  # pragma: no cover - _miss raises

    def _miss(self, looks: list[tuple[str, Frame]], why: str) -> None:
        log.info(format_event("research_row_missed", looks=len(looks), why=why))
        if self._dump is not None:
            self._dump(looks)
        raise _End(UpgradeStatus.ABORTED, why)

    def _after_entry(
        self, row: MenuRow, resources: Mapping[str, int | None]
    ) -> tuple[UpgradeStatus, str]:
        """R8: the research dialog, its one confirm and the proof (``research_confirm``)."""
        assert self._decision is not None and self._decision.pay is not None
        step = ResearchConfirm(
            self._cfg,
            self.menu,
            self.lab,
            read_hud=self._read_hud,
            after_tap_s=self._after_tap_s,
            sleep=self._sleep,
            clock=self._clock,
            capture=self._capture,
            dump=self._dump,
        )
        self._confirm = step.report
        return step.run(row, self._decision.pay, resources)

    # -- R9 --------------------------------------------------------------------------

    def _finish(self, status: UpgradeStatus, reason: str) -> tuple[UpgradeStatus, str]:
        why = self._leave()
        if not why:
            return status, reason
        log.warning(format_event("research_not_home", why=why))
        if self._capture is not None:
            self._capture(self.lab.shot(), "research_not_home")
        return UpgradeStatus.NOT_HOME, f"{reason}; {why}" if reason else why

    def _leave(self) -> str:
        """Back to the plain village (see R9); why not."""
        deadline = self._clock() + LEAVE_S
        while True:
            frame = self.lab.shot()
            tab = shown_tab(frame)
            if tab is not None and tab != BUILDERS and self.lab.remaining("builders_tab") > 0:
                outcome = self.lab.tab(BUILDERS)
                if outcome.sent:
                    self._sleep(self._after_tap_s)
                    continue
            screen = self.lab.screen(frame)
            if tab in (None, BUILDERS) and (screen in HOME_SCREENS or not self._entered):
                return self.home.leave(self.menu, max(deadline - self._clock(), 0.0))
            if self._clock() >= deadline:
                return f"the screen stayed {TAB_SCREENS.get(tab, screen.value)}"
            self._sleep(REST_S)

    def _stuck(self, frame: Frame, why: str) -> None:
        log.warning(format_event("research_stuck", why=why))
        if self._capture is not None:
            self._capture(frame, "research_stuck")
        raise _End(UpgradeStatus.STUCK, why)


def _menu(page: ResearchPage) -> MenuPage:
    """``page`` as the builders tab's page type (``same_page`` reads its rows only)."""
    return MenuPage(page.rows, page.lab)
