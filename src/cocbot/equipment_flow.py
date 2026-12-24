"""One call of the equipment feature, from the village back to the village.

E1  a fresh frame shows the village with its builder face and nothing selected (else
    ``not_ready``: nothing was tapped);
E2  tap the builder face; two fresh frames show the menu. The anvil tab is tapped unless
    it is lit already; two fresh frames show "Hero Equipment" (else: menu X, ``unread``);
E3  two fresh frames show the same ore counters (all three read) and the same equipped
    rows; ``equipment_rules.choose`` picks a row (none: menu X, ``nothing``);
E4  tap the row's name; two fresh frames show the dialog with the X, a title "Upgrade
    <Name> ..." naming the chosen item, the green "Confirm", a price line of numbers and
    ore icons only that equals the row's price, the dialog's counters equal to the tab's,
    and a price the rules allow (else: dumped, dialog X, menu X, ``refused``);
E5  ``dry_run``: log, dialog X, menu X (``dry_run``). Else tap Confirm once;
E6  two fresh frames show the dialog of the same item, no longer a question nor
    "Confirm", and every counter lower by exactly the price (else dumped: ``unproven``,
    the dialog and menu are closed if their X shows);
E7  dialog X; two fresh frames show the tab; again from E3 while the call's limit allows;
E8  menu X; two fresh frames show the village (else dumped: ``not_home``).

An error out of a step (a device, vision or tapper error) ends the call as ``error`` (the
tapper's own ``EquipmentError``: ``unknown``) after ``tidy``: a dialog and the menu left
open are closed by their X with a fresh tapper that has no row and no Confirm to send. A
locked session or a minimised window is raised as it is: ``tidy`` waits for a later tick.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot.device import Device
from cocbot.equipment_config import EquipmentConfig
from cocbot.equipment_layout import (
    ANVIL_TAB_POINT,
    BUILDERS_TAB_POINT,
    CONFIRM_POINT,
    DIALOG_X_POINT,
    MENU_X_POINT,
    OPEN_POINT,
)
from cocbot.equipment_rules import choose, refusal
from cocbot.equipment_tap import DryStop, EquipmentError, EquipmentTapper
from cocbot.equipment_vision import (
    Row,
    confirm_label,
    dialog_shown,
    forge_shown,
    read_dialog_ore,
    read_ore,
    read_price_line,
    read_rows,
    title_item,
    title_question,
)
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.geometry import Frame
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_screens import builder_face, menu_x
from cocbot.upgrade_menu_vision import is_builder_menu

log = logging.getLogger("cocbot.equipment")

TIMEOUT_S = 4.0
VERIFY_S = 6.0
POLL_S = 0.4
SAME_PX = 3


class EquipmentStatus(StrEnum):
    UPGRADED = "upgraded"
    DRY_RUN = "dry_run"
    NOTHING = "nothing"
    NOT_READY = "not_ready"
    UNREAD = "unread"
    REFUSED = "refused"
    UNKNOWN = "unknown"
    NOT_HOME = "not_home"
    # A device, screenshot or vision error ended the call (retried after interval_s).
    ERROR = "error"
    # Confirm was tapped but the purchase was not proven: the only outcome that stops.
    UNPROVEN = "unproven"


@dataclass
class EquipmentResult:
    status: EquipmentStatus = EquipmentStatus.NOTHING
    reason: str = ""
    upgraded: list[tuple[str, dict[str, int]]] = field(default_factory=list)
    refused: str | None = None
    taps: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


class _Done(Exception):
    def __init__(self, status: EquipmentStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class _Tab:
    ore: dict[str, int | None]
    rows: list[Row]


@dataclass(frozen=True)
class _Dialog:
    item: str | None
    question: bool
    confirm: bool
    price: dict[str, int] | None
    ore: dict[str, int | None]


def _same_rows(a: list[Row], b: list[Row]) -> bool:
    return len(a) == len(b) and all(
        x.item == y.item and abs(x.top - y.top) <= SAME_PX and x.price == y.price
        for x, y in zip(a, b, strict=True)
    )


def _read_dialog(frame: Frame) -> _Dialog | None:
    if not dialog_shown(frame):
        return None
    return _Dialog(
        title_item(frame),
        title_question(frame),
        confirm_label(frame),
        read_price_line(frame),
        read_dialog_ore(frame),
    )


class EquipmentFlow:
    def __init__(
        self,
        device: Device,
        is_village: Callable[[Frame], bool],
        cfg: EquipmentConfig,
        *,
        dump: Callable[[Frame, str], None],
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout_s: float = TIMEOUT_S,
        verify_s: float = VERIFY_S,
        poll_s: float = POLL_S,
    ) -> None:
        self._device = device
        self._is_village = is_village
        self._cfg = cfg
        self._dump = dump
        self._sleep = sleep
        self._clock = clock
        self._timeout_s = timeout_s
        self._verify_s = verify_s
        self._poll_s = poll_s
        self.tapper: EquipmentTapper | None = None

    # --- helpers ---------------------------------------------------------------------
    def _home(self, frame: Frame) -> bool:
        return (
            self._is_village(frame)
            and builder_face(frame) is not None
            and menu_x(frame) is None
            and not dialog_shown(frame)
        )

    def _await(self, check: Callable[[Frame], bool], timeout_s: float | None = None):
        """Fresh frames until two in a row pass ``check`` (True) or the time is up. A frame
        that passes always gets its second look: on a busy computer one look can take longer
        than the whole time."""
        deadline = self._clock() + (self._timeout_s if timeout_s is None else timeout_s)
        hits = 0
        while True:
            frame = self._device.screenshot()
            hits = hits + 1 if check(frame) else 0
            if hits >= 2:
                return frame, True
            if hits == 0 and self._clock() >= deadline:
                return frame, False
            self._sleep(self._poll_s)

    def _tap(self, kind: str, point) -> None:
        assert self.tapper is not None
        self.tapper.tap(kind, point)

    def _close(self, status: EquipmentStatus, why: str) -> _Done:
        """From the tab or a dialog over it: dialog X (when shown), the builders tab (the
        menu opens on the tab it was closed on; the upgrade menu expects the builders'),
        menu X, the village."""
        frame = self._device.screenshot()
        if dialog_shown(frame):
            self._tap("dialog_x", DIALOG_X_POINT)
            frame, _ = self._await(lambda shot: menu_x(shot) is not None)
        if menu_x(frame) is None:
            self._dump(frame, "equipment_not_home")
            keep = status is EquipmentStatus.UNPROVEN
            return _Done(status if keep else EquipmentStatus.NOT_HOME, f"{why}; no menu X")
        if not is_builder_menu(frame) and not dialog_shown(frame):
            self._tap("builders_tab", BUILDERS_TAB_POINT)
            frame, lit = self._await(is_builder_menu)
            if not lit:
                log.warning(format_event("equipment_builders_tab_not_lit"))
            if menu_x(frame) is None:
                self._dump(frame, "equipment_not_home")
                keep = status is EquipmentStatus.UNPROVEN
                why = f"{why}; no menu X after the builders tab"
                return _Done(status if keep else EquipmentStatus.NOT_HOME, why)
        self._tap("menu_x", MENU_X_POINT)
        frame, home = self._await(self._home)
        if not home:
            self._dump(frame, "equipment_not_home")
            keep = status is EquipmentStatus.UNPROVEN
            why = f"{why}; the village did not come back"
            return _Done(status if keep else EquipmentStatus.NOT_HOME, why)
        return _Done(status, why)

    # --- the call --------------------------------------------------------------------
    def run(self, limit: int, skip: frozenset[str] = frozenset()) -> EquipmentResult:
        """Up to ``limit`` upgrades; items in ``skip`` are not chosen."""
        self.tapper = EquipmentTapper(self._device, self._sleep, limit)
        result = EquipmentResult()
        try:
            self._body(result, limit, skip)
        except _Done as done:
            result.status, result.reason = done.status, done.reason
        except DryStop as stop:
            result.status, result.reason = EquipmentStatus.DRY_RUN, f"dry-run device: {stop}"
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            mine = isinstance(exc, EquipmentError)
            result.status = EquipmentStatus.UNKNOWN if mine else EquipmentStatus.ERROR
            result.reason = " ".join(str(exc).split())
            log.warning(format_event("equipment_error") + f" - {result.reason}")
            taps = list(self.tapper.taps)
            self.tidy()
            self.tapper.taps[:0] = taps
        if result.status is EquipmentStatus.NOTHING and result.upgraded:
            result.status = EquipmentStatus.UPGRADED
        result.taps = list(self.tapper.taps)
        log.info(
            format_event("equipment_result", status=result.status.value, n=len(result.upgraded))
            + f" - {result.reason or '-'}"
        )
        return result

    def tidy(self) -> bool:
        """Close the equipment dialog and the builder menu if one shows (True when one
        did). A fresh tapper may send only dialog X, the builders tab and menu X. Errors
        are logged, a locked session or a minimised window is raised."""
        self.tapper = EquipmentTapper(self._device, self._sleep, 0)
        try:
            frame = self._device.screenshot()
            if not dialog_shown(frame) and menu_x(frame) is None:
                return False
            done = self._close(EquipmentStatus.NOTHING, "tidied")
        except (SessionLocked, WindowMinimized):
            raise
        except (BotError, DryStop) as exc:
            log.warning(format_event("equipment_tidy_failed") + f" - {exc}")
            return True
        log.info(format_event("equipment_tidied", status=done.status.value))
        return True

    def _body(self, result: EquipmentResult, limit: int, skip: frozenset[str]) -> None:
        if not self._home(self._device.screenshot()):
            raise _Done(EquipmentStatus.NOT_READY, "the village with nothing open is not shown")
        self._open()
        while len(result.upgraded) < limit:
            tab = self._read_tab()
            done = skip | {item for item, _ in result.upgraded}
            row, lines = choose(self._cfg, tab.rows, tab.ore, done)
            result.lines.extend(lines)
            for line in lines:
                log.info(format_event("equipment_rule") + f" - {line}")
            if row is None:
                break
            self._upgrade(result, row, tab)
        raise self._close(EquipmentStatus.NOTHING, "done")

    def _open(self) -> None:
        self._tap("menu_open", OPEN_POINT)
        frame, ok = self._await(lambda shot: menu_x(shot) is not None and not dialog_shown(shot))
        if not ok:
            self._dump(frame, "equipment_unknown")
            raise _Done(EquipmentStatus.UNKNOWN, "the builder menu did not open")
        if not forge_shown(frame):
            self._tap("anvil_tab", ANVIL_TAB_POINT)
            frame, ok = self._await(forge_shown)
            if not ok:
                self._dump(frame, "equipment_unread")
                raise self._close(EquipmentStatus.UNREAD, "the Hero Equipment tab is not shown")

    def _read_tab(self) -> _Tab:
        tabs = []
        for _ in range(2):
            frame = self._device.screenshot()
            if not forge_shown(frame):
                self._dump(frame, "equipment_unread")
                raise self._close(EquipmentStatus.UNREAD, "the tab went away")
            tabs.append(_Tab(read_ore(frame), read_rows(frame)))
        a, b = tabs
        if a.ore != b.ore or any(v is None for v in a.ore.values()):
            raise self._close(EquipmentStatus.UNREAD, f"the ore counters are unclear: {a.ore}")
        if not _same_rows(a.rows, b.rows):
            raise self._close(EquipmentStatus.UNREAD, "the rows differ between two looks")
        log.info(format_event("equipment_tab", rows=len(b.rows), **b.ore))
        return b

    def _check(self, dialog: _Dialog | None, row: Row, tab: _Tab) -> str:
        """Why the dialog may not be confirmed for ``row`` ("" when it may)."""
        if dialog is None:
            return "no dialog"
        if dialog.item != row.item:
            return f"the title names {dialog.item or '?'}"
        if not dialog.question or not dialog.confirm:
            return "not the question with a green Confirm"
        if dialog.price is None:
            return "the button shows something else than numbers and ore icons"
        if dialog.price != {"shiny": row.price}:
            return f"the button price {dialog.price} is not the list price {row.price}"
        if dialog.ore != tab.ore:
            return f"the dialog counters {dialog.ore} are not the tab's {tab.ore}"
        return refusal(self._cfg, dialog.price, dialog.ore)

    def _refuse(self, result: EquipmentResult, frame: Frame, item: str, why: str) -> _Done:
        self._dump(frame, "equipment_refused")
        result.refused = item
        log.warning(format_event("equipment_refused", item=item) + f" - {why}")
        return self._close(EquipmentStatus.REFUSED, f"{item}: {why}")

    def _upgrade(self, result: EquipmentResult, row: Row, tab: _Tab) -> None:
        self._tap("row", row.tap)
        frame, ok = self._await(dialog_shown)
        if not ok:
            raise self._refuse(result, frame, row.item, "no dialog opened")
        first = _read_dialog(frame)
        why = self._check(first, row, tab)
        frame = self._device.screenshot()
        second = _read_dialog(frame)
        if not why and second != first:
            why = "the dialog changed between two looks"
        if why:
            raise self._refuse(result, frame, row.item, why)
        assert first is not None and first.price is not None
        price = first.price
        if self._cfg.dry_run:
            line = f"would confirm {row.item} for {price}"
            result.lines.append(line)
            log.info(format_event("equipment_would_confirm", item=row.item) + f" - {line}")
            raise self._close(EquipmentStatus.DRY_RUN, "dry_run: Confirm not tapped")
        expected = {
            ore: (have if have is None else have - price.get(ore, 0))
            for ore, have in tab.ore.items()
        }
        self._tap("confirm", CONFIRM_POINT)

        def paid(shot: Frame) -> bool:
            after = _read_dialog(shot)
            return (
                after is not None
                and after.item == row.item
                and not after.question
                and not after.confirm
                and after.ore == expected
            )

        frame, proven = self._await(paid, self._verify_s)
        if not proven:
            self._dump(frame, "equipment_unproven")
            why = f"{row.item}: after Confirm the counters did not drop to {expected}"
            raise self._close(EquipmentStatus.UNPROVEN, why)
        result.upgraded.append((row.item, price))
        log.info(format_event("equipment_upgraded", item=row.item, **price))
        self._tap("dialog_x", DIALOG_X_POINT)
        frame, ok = self._await(forge_shown)
        if not ok:
            self._dump(frame, "equipment_unread")
            raise self._close(EquipmentStatus.UNREAD, "the tab did not come back")
