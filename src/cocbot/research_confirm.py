"""R8 of lab research (``research_flow``): the dialog a lab row opens, its one confirm and
the proof of the payment. Inputs: ``MenuTapper.confirm`` (the green confirm, latched once
per call) and ``ResearchTapper.close_dialog`` (the dialog's red X); nothing else.

D1  wait up to DIALOG_S for the research dialog (an upgrade dialog or its red X under a
    "Level" title). None: the looks at the screen are dumped (``logs/menu``) and saved
    (``captures/``, ``research_next_<screen>``); the call ends ``dry_run`` with
    ``dry_run``, else ``aborted``.
D2  two fresh looks must pass ``check_research_dialog`` (the unit's title at the badge's
    level, the green "Confirm" with the paying resource's icon, no gem, the row's exact
    price, the price within the storage above the reserve), with the same price. Else the
    look is saved (``research_dialog_<reason>``), the X tapped, ``aborted``.
D3  ``dry_run``: ``research_would_confirm`` is logged, the X tapped, ``dry_run``.
D4  the green confirm, once (``MenuTapper.confirm`` checks frames A and B again; it
    raises on a second call). After it the button turns into "Finish Now" with gems at
    the same place: it is never tapped again, whatever shows.
D5  within VERIFY_S: the title "Upgrading <unit> to Level <n>" on two looks in a row
    (``started``); the "Upgrade <unit> ...?" dialog on the last look means it stayed.
D6  the X; on the lab tab the paying counter read alike on two looks: dropped by exactly
    the price (``paid``).
D7  ``started`` or ``paid``: ``research_paid``, ``done``. The dialog stayed and nothing
    was paid: ``aborted`` (never a second confirm). Else ``unverified``.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.geometry import Frame
from cocbot.research_config import ResearchConfig
from cocbot.research_dialog import UPGRADE, UPGRADING, check_research_dialog, dialog_state, x_shown
from cocbot.research_layout import FORGE, LAB
from cocbot.research_tap import ResearchTapper
from cocbot.research_vision import read_lab, shown_tab
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_dump import MenuDump
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_verify import LOOK_S, Capture, HudReader
from cocbot.upgrade_menu_vision import MenuRow
from cocbot.upgrade_result import UpgradeStatus

log = logging.getLogger("cocbot.research")

# How long the dialog may take to show after the row's tap.
DIALOG_S = 5.0
# Looks at a screen that is not the dialog (all dumped).
NEXT_LOOKS = 3
# How long the dialog may take to turn "Upgrading", and the lab tab to show after the X.
VERIFY_S = 6.0
# How the log names the screen of a tab the classifier does not know.
TAB_SCREENS = {LAB: "lab_tab", FORGE: "forge_tab"}
DIALOG_SCREEN = "research_dialog"


@dataclass
class ConfirmReport:
    """What R8 saw and did."""

    next_screen: str | None = None
    price: int | None = None
    confirmed: bool = False
    started: bool = False
    paid: bool = False


class ResearchConfirm:
    def __init__(
        self,
        cfg: ResearchConfig,
        menu: MenuTapper,
        lab: ResearchTapper,
        *,
        read_hud: HudReader,
        after_tap_s: float,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        capture: Capture | None = None,
        dump: MenuDump | None = None,
    ) -> None:
        self._cfg = cfg
        self.menu = menu
        self.lab = lab
        self._read_hud = read_hud
        self._after_tap_s = after_tap_s
        self._sleep = sleep
        self._clock = clock
        self._capture = capture
        self._dump = dump
        self.report = ConfirmReport()

    def run(
        self, row: MenuRow, resource: str, resources: Mapping[str, int | None]
    ) -> tuple[UpgradeStatus, str]:
        looks = self._wait_dialog()
        if looks[-1][0] != DIALOG_SCREEN:
            return self._no_dialog(row, looks)
        self.report.next_screen = DIALOG_SCREEN
        held = resources.get(resource)
        storage = None if held is None else held - self._cfg.reserve(resource)
        price, why = self._checked(row, resource, storage)
        if why:
            return self._x_out(UpgradeStatus.ABORTED, why)
        self.report.price = price
        if self._cfg.dry_run:
            log.info(
                format_event(
                    "research_would_confirm", unit=row.name_id, price=price, resource=resource
                )
            )
            return self._x_out(UpgradeStatus.DRY_RUN, "dry_run: the dialog was verified")

        def same(frame: Frame) -> str:
            again = check_research_dialog(frame, row, resource, storage)
            if not again.ok:
                return f"dialog check {again.reason}"
            return "" if again.price == price else f"the price changed to {again.price}"

        outcome = self.menu.confirm(same)
        if not outcome.sent:
            return self._x_out(UpgradeStatus.ABORTED, f"the confirm was withheld: {outcome.why}")
        self.report.confirmed = True
        log.info(
            format_event("research_confirmed", unit=row.name_id, price=price, resource=resource)
        )
        assert price is not None and held is not None
        return self._verify(row, resource, held, price)

    # -- D1 .. D2 --------------------------------------------------------------------

    def _wait_dialog(self) -> list[tuple[str, Frame]]:
        """Looks until the dialog shows (its last look labelled ``DIALOG_SCREEN``) or
        DIALOG_S passed (the last NEXT_LOOKS looks)."""
        deadline = self._clock() + DIALOG_S
        looks: list[tuple[str, Frame]] = []
        while True:
            frame = self.lab.shot()
            if self.lab.screen(frame) is Screen.UPGRADE_DIALOG or x_shown(frame):
                return [(DIALOG_SCREEN, frame)]
            looks = [*looks[-(NEXT_LOOKS - 1) :], ("", frame)]
            if self._clock() >= deadline:
                return looks
            self._sleep(LOOK_S)

    def _no_dialog(self, row: MenuRow, looks: list[tuple[str, Frame]]) -> tuple[UpgradeStatus, str]:
        frame = looks[-1][1]
        tab = shown_tab(frame)
        screen = self.lab.screen(frame).value
        shown = TAB_SCREENS.get(tab, f"tab_{tab}") if tab is not None else screen
        self.report.next_screen = shown
        log.info(
            format_event("research_next_screen", item=row.name_id or "-", screen=shown)
            + " - no research dialog: nothing is confirmed"
        )
        if self._dump is not None:
            self._dump([(f"research_next{index + 1}", f) for index, (_, f) in enumerate(looks)])
        if self._capture is not None:
            self._capture(frame, f"research_next_{shown}")
        what = "the tap opened nothing" if tab == LAB else f"the tap opened {shown}"
        if self._cfg.dry_run:
            return UpgradeStatus.DRY_RUN, f"dry_run: {what}; its looks were saved"
        return UpgradeStatus.ABORTED, f"no research dialog: {what}"

    def _checked(self, row: MenuRow, resource: str, storage: int | None) -> tuple[int | None, str]:
        """The price two fresh looks agree on; else why not (the failing look saved)."""
        prices = set()
        for index in range(2):
            if index:
                self._sleep(LOOK_S)
            frame = self.lab.shot()
            verdict = check_research_dialog(frame, row, resource, storage)
            if not verdict.ok:
                log.info(format_event("research_dialog_refused", reason=verdict.reason))
                if self._capture is not None:
                    self._capture(frame, f"research_dialog_{verdict.reason}")
                return None, f"dialog check {verdict.reason}"
            prices.add(verdict.price)
        if len(prices) != 1:
            return None, "the dialog's price changed between the looks"
        return prices.pop(), ""

    # -- D4 .. D7 --------------------------------------------------------------------

    def _verify(
        self, row: MenuRow, resource: str, held: int, price: int
    ) -> tuple[UpgradeStatus, str]:
        deadline = self._clock() + VERIFY_S
        states: list[str] = []
        looks: list[tuple[str, Frame]] = []
        while self._clock() < deadline:
            self._sleep(LOOK_S)
            frame = self.lab.shot()
            states.append(dialog_state(frame, row.name_id, row.badge))
            looks.append((f"research_after_confirm{len(looks) + 1}", frame))
            if states[-2:] == [UPGRADING, UPGRADING]:
                self.report.started = True
                break
        stayed = bool(states) and states[-1] == UPGRADE
        if not self.report.started and self._dump is not None:
            self._dump(looks[-NEXT_LOOKS:])
        closed = self.lab.close_dialog()
        value = None
        if closed.sent:
            self._sleep(self._after_tap_s)
            value = self._counter(resource)
        self.report.paid = value is not None and held - value == price
        if self.report.started or self.report.paid:
            log.info(
                format_event(
                    "research_paid", unit=row.name_id, price=price, resource=resource,
                    started=self.report.started, counter=self.report.paid,
                )
            )  # fmt: skip
            return UpgradeStatus.DONE, ""
        if not closed.sent:
            why = f"the dialog's X was not tapped: {closed.why}"
        elif value is None:
            why = f"the {resource} counter was not read twice alike on the lab tab"
        else:
            why = f"{resource} dropped by {held - value}, not {price}"
        if stayed:
            return (
                UpgradeStatus.ABORTED,
                f"the dialog stayed after the confirm (never tapped again); {why}",
            )
        return UpgradeStatus.UNVERIFIED, f"no Upgrading title seen; {why}"

    def _counter(self, resource: str) -> int | None:
        """The paying counter on the lab tab, read alike on two looks in a row."""
        deadline = self._clock() + VERIFY_S
        last: int | None = None
        while True:
            frame = self.lab.shot()
            value = None
            if shown_tab(frame) == LAB:
                value = self._read_hud(frame, Screen.BUILDER_MENU).get(resource)
                if value is not None and value == last:
                    log.info(format_event("research_counter", **{resource: value}, lab=_lab(frame)))
                    return value
            last = value
            if self._clock() >= deadline:
                return None
            self._sleep(LOOK_S)

    def _x_out(self, status: UpgradeStatus, why: str) -> tuple[UpgradeStatus, str]:
        """Tap the dialog's X; the call's way home goes on from the lab tab."""
        closed = self.lab.close_dialog()
        if closed.sent:
            self._sleep(self._after_tap_s)
            return status, why
        return status, f"{why}; the dialog's X was not tapped: {closed.why}"


def _lab(frame: Frame) -> str:
    lab = read_lab(frame)
    return "/".join(map(str, lab)) if lab else "-"
