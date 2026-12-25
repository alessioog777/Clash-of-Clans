"""M8 and M9 of the builder-menu call (``upgrade_menu_flow``): the dialog of the tapped row.

The dialog passes its spec on every look with one price, the green confirm goes out once,
the payment is proven. A dialog that fails a check, or a window that is no upgrade dialog
(``upgrade_dialog_refused``: "Supercharge", "(Locked)"), is refused: captured, counted
against its row by the chooser (walls: not) and the call ends aborted; M10 closes it by
its X. Any other screen ends the call stuck, without a tap.
"""

import logging
from collections.abc import Callable

from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_dialog import HERO_SPEC, MENU_SPEC, MENU_WALL_SPEC, check_dialog
from cocbot.upgrade_dialog_refused import refused_window
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_snapshot import MenuSnapshot
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_verify import LOOK_S, Capture
from cocbot.upgrade_menu_vision import MenuRow
from cocbot.upgrade_menu_wall_flow import wall_cap
from cocbot.upgrade_menu_walls_run import Village
from cocbot.upgrade_priority import MenuDecision, UpgradeChooser
from cocbot.upgrade_result import UpgradeStatus

log = logging.getLogger("cocbot.upgrade")


class DialogStep:
    """Mixed into ``MenuUpgrade``: its tapper, chooser, waits and decision."""

    tapper: MenuTapper
    _cfg: MenuConfig
    _chooser: UpgradeChooser
    _capture: Capture | None
    _sleep: Callable[[float], None]
    _decision: MenuDecision | None
    _snapshot: MenuSnapshot | None
    _price: int | None
    _spent: int
    _builders: int | None
    _wait: Callable[..., Frame]
    _prove: Callable[..., tuple[UpgradeStatus, str, int | None]]

    def _tell_bought(self) -> None:
        """The chooser forgets the misses of a building or hero this call has paid."""
        snap, decision = self._snapshot, self._decision
        if not self._spent or snap is None or decision is None or decision.index is None:
            return
        if decision.item and snap.rows[decision.index].kind != "wall":
            self._chooser.row_bought(decision.item)

    def _refuse_dialog(
        self, frame: Frame, kind: str, row: MenuRow, reason: str
    ) -> tuple[UpgradeStatus, str]:
        if self._capture is not None:
            self._capture(frame, f"menu_dialog_{reason.replace(' ', '_')}")
        if kind != "wall" and self._decision is not None and self._decision.item:
            self._chooser.refuse_row(self._decision.item, row.badge)
        return UpgradeStatus.ABORTED, f"dialog check {reason}"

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

        frame = self._wait(Screen.UPGRADE_DIALOG, "the dialog did not open", refused_window)
        if window := refused_window(frame):
            # Closed by its own X on the way home (``MenuHome.leave``), nothing else of it.
            return self._refuse_dialog(frame, kind, row, f"window {window}")
        prices = set()
        for index in range(spec.looks):
            if index:
                self._sleep(LOOK_S)
                frame = self.tapper.shot()
            result = verdict(frame)
            if not result.ok:
                return self._refuse_dialog(frame, kind, row, result.reason)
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
