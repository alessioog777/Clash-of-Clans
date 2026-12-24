"""One use of a magic item or of an event treat, from the village back to the village.

Item (``use_item``):

I1  a fresh frame shows the village, its backpack and box buttons, nothing open (else
    ``not_ready``: nothing was tapped, the caller may try again later);
I2  tap the backpack; two fresh frames show "Magic Items" (no dialog);
I3  the item's icon is found in exactly one slot (else: close, ``not_found``); a fresh
    frame finds it at the same place; tap it;
I4  two fresh frames show a dialog whose title is the item's (else: dialog X, close,
    ``wrong_title``) and the green "Use" (else: close, ``no_use``). "Sell" is never
    tapped: the tapper refuses every point on it;
I5  ``dry_run``: log, dialog X, backpack X (``dry_run``). Else a fresh frame shows the
    same title and "Use" again; ``before_use`` notes the item (the potion log; when that
    fails: dialog X, close, ``unknown``); tap "Use";
I6  two fresh frames show the backpack without a dialog: used. Or they show the confirm
    dialog ("Speed Up Builders?", "Boost Troops and Spells?", ``items_confirm``): a fresh
    frame must show the item's own title and its blue button with the item's own icon and
    no gem, else it is dumped and closed by its red X (``unknown``); tap the button once;
    two fresh frames show the backpack, and under the item's slot a new green timer or a
    changed count (else dumped: ``unknown``); used.
    Anything else (the same dialog still open, an unknown screen) is dumped and closed by
    the X of a dialog or of the backpack seen right there, nothing else (``unknown``);
I7  backpack X; two fresh frames show the village (else dumped: ``not_home``).

Treat (``use_treat``): the village with nothing open; tap the box; two fresh frames show
the treat bar over the village; the caller chooses a card; ``dry_run``: close the box.
Else a fresh frame shows the same card at the same place; tap its "Use"; the next frames
must show the village (else dumped, no further tap: ``unknown``); tap the box when the
bar is still open; two fresh frames show the village without the bar.
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot.device import Device
from cocbot.geometry import Frame, Point
from cocbot.items_confirm import confirm_button, confirm_shown, use_seen
from cocbot.items_layout import (
    BACKPACK_POINT,
    BAG_X_POINT,
    BOX_POINT,
    CONFIRM_X_POINT,
    DIALOG_X_POINT,
    ITEM_NAMES,
    USE_POINT,
)
from cocbot.items_tap import DryStop, ItemsTapper
from cocbot.items_vision import (
    TreatCard,
    bag_shown,
    dialog_shown,
    dialog_title,
    find_slot,
    home_buttons,
    read_bar,
    sell_button,
    use_button,
)
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.items")

TIMEOUT_S = 4.0
POLL_S = 0.4
SAME_PX = 3

Chooser = Callable[[Sequence[TreatCard]], tuple[TreatCard | None, list[str]]]


class ItemsStatus(StrEnum):
    USED = "used"
    DRY_RUN = "dry_run"
    NOTHING = "nothing"
    NOT_FOUND = "not_found"
    NO_USE = "no_use"
    WRONG_TITLE = "wrong_title"
    UNKNOWN = "unknown"
    NOT_HOME = "not_home"
    # The village with nothing open was not shown at the start: nothing was tapped.
    NOT_READY = "not_ready"


# Outcomes after which the routine goes on; any other stops it for the run.
GOES_ON = frozenset(
    {ItemsStatus.USED, ItemsStatus.DRY_RUN, ItemsStatus.NOTHING, ItemsStatus.NOT_FOUND,
     ItemsStatus.NO_USE}
)  # fmt: skip


@dataclass
class ItemsResult:
    what: str
    status: ItemsStatus = ItemsStatus.NOTHING
    reason: str = ""
    taps: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


class _Done(Exception):
    def __init__(self, status: ItemsStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class ItemsFlow:
    def __init__(
        self,
        device: Device,
        is_village: Callable[[Frame], bool],
        *,
        dry_run: bool,
        dump: Callable[[Frame, str], None],
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        on_bag: Callable[[Frame], None] | None = None,
        before_use: Callable[[str], None] | None = None,
        timeout_s: float = TIMEOUT_S,
        poll_s: float = POLL_S,
    ) -> None:
        self._device = device
        self._is_village = is_village
        self._dry_run = dry_run
        self._dump = dump
        self._sleep = sleep
        self._clock = clock
        self._on_bag = on_bag
        self._before_use = before_use
        self._timeout_s = timeout_s
        self._poll_s = poll_s
        self.tapper = ItemsTapper(device, sleep)

    # --- helpers ---------------------------------------------------------------------
    def _home(self, frame: Frame) -> bool:
        return (
            self._is_village(frame)
            and home_buttons(frame)
            and read_bar(frame) is None
            and not bag_shown(frame)
            and not dialog_shown(frame)
        )

    def _await(self, check: Callable[[Frame], bool]) -> tuple[Frame, bool]:
        """Fresh frames until two in a row pass ``check`` (True) or the time is up. A frame
        that passes always gets its second look: on a busy computer one look can take longer
        than the whole time."""
        deadline = self._clock() + self._timeout_s
        hits = 0
        while True:
            frame = self._device.screenshot()
            hits = hits + 1 if check(frame) else 0
            if hits >= 2:
                return frame, True
            if hits == 0 and self._clock() >= deadline:
                return frame, False
            self._sleep(self._poll_s)

    def _bail(self, frame: Frame, status: ItemsStatus, why: str) -> _Done:
        """Dump ``frame``; close what an X of a dialog or of the backpack shows there."""
        self._dump(frame, f"items_{status.value}")
        if dialog_shown(frame):
            self.tapper.tap("dialog_x", DIALOG_X_POINT)
        elif bag_shown(frame):
            self.tapper.tap("bag_x", BAG_X_POINT)
        return _Done(status, why)

    def _run(self, what: str, body: Callable[[ItemsResult], None]) -> ItemsResult:
        result = ItemsResult(what)
        try:
            body(result)
        except _Done as done:
            result.status, result.reason = done.status, done.reason
        except DryStop as stop:
            result.status, result.reason = ItemsStatus.DRY_RUN, f"dry-run device: {stop} logged"
        result.taps = list(self.tapper.taps)
        log.info(
            format_event("items_result", what=what, status=result.status.value)
            + f" - {result.reason or '-'}"
        )
        return result

    def _start(self) -> None:
        frame = self._device.screenshot()
        if not self._home(frame):
            raise _Done(ItemsStatus.NOT_READY, "the village with nothing open is not shown")

    def _close_bag(self, status: ItemsStatus, why: str) -> _Done:
        frame = self._device.screenshot()
        if not bag_shown(frame):
            return self._bail(frame, ItemsStatus.UNKNOWN, "the backpack is not shown to close")
        self.tapper.tap("bag_x", BAG_X_POINT)
        frame, home = self._await(self._home)
        if not home:
            self._dump(frame, "items_not_home")
            return _Done(ItemsStatus.NOT_HOME, "the village did not come back")
        return _Done(status, why)

    def _close_dialog(self, status: ItemsStatus, why: str) -> _Done:
        self.tapper.tap("dialog_x", DIALOG_X_POINT)
        frame, ok = self._await(bag_shown)
        if not ok:
            return self._bail(frame, ItemsStatus.UNKNOWN, "the backpack did not come back")
        return self._close_bag(status, why)

    # --- an item ---------------------------------------------------------------------
    def use_item(self, item: str) -> ItemsResult:
        if item not in ITEM_NAMES or not ITEM_NAMES[item].use:
            raise ValueError(f"item {item!r} is not one whose dialog has a Use button")
        return self._run(item, lambda result: self._item(item, result))

    def _item(self, item: str, result: ItemsResult) -> None:
        self._start()
        self.tapper.tap("bag_open", BACKPACK_POINT)
        frame, ok = self._await(bag_shown)
        if not ok:
            raise self._bail(frame, ItemsStatus.UNKNOWN, "the backpack did not open")
        if self._on_bag is not None:
            self._on_bag(frame)
        before = frame
        slot = find_slot(frame, item)
        if slot is None:
            raise self._close_bag(ItemsStatus.NOT_FOUND, "the item is not in the backpack")
        again = find_slot(self._device.screenshot(), item)
        if again is None or not _near(again, slot):
            raise self._close_bag(ItemsStatus.NOT_FOUND, "the item moved or vanished")
        self.tapper.tap("item_slot", slot)
        frame, ok = self._await(dialog_shown)
        if not ok:
            raise self._bail(frame, ItemsStatus.UNKNOWN, "no item dialog opened")
        title = dialog_title(frame)
        if title != item:
            self._dump(frame, "items_wrong_title")
            raise self._close_dialog(ItemsStatus.WRONG_TITLE, f"the dialog shows {title or '?'}")
        if use_button(frame) is None:
            raise self._close_dialog(ItemsStatus.NO_USE, "the dialog has no Use button")
        if self._dry_run:
            result.lines.append(f"would use {item}")
            log.info(format_event("items_would_use", item=item))
            raise self._close_dialog(ItemsStatus.DRY_RUN, "dry_run: Use not tapped")
        frame = self._device.screenshot()
        if dialog_title(frame) != item or use_button(frame) is None:
            raise self._bail(frame, ItemsStatus.UNKNOWN, "the dialog changed before Use")
        if self._before_use is not None:
            try:
                self._before_use(item)
            except OSError as exc:
                why = f"the potion log was not written: {exc}"
                raise self._close_dialog(ItemsStatus.UNKNOWN, why) from exc
        self.tapper.tap("item_use", USE_POINT)
        frame, ok = self._await(lambda shot: bag_shown(shot) or confirm_shown(shot))
        if not ok:
            raise self._bail(frame, ItemsStatus.UNKNOWN, "after Use the backpack did not return")
        if confirm_shown(frame):
            raise self._confirm(item, before, slot)
        raise self._close_bag(ItemsStatus.USED, "used")

    def _confirm(self, item: str, before: Frame, slot: Point) -> _Done:
        """The confirm dialog after Use: its blue button once, or its X when unclear."""
        frame = self._device.screenshot()
        point = confirm_button(frame, item)
        if not confirm_shown(frame):
            return self._bail(frame, ItemsStatus.UNKNOWN, "the confirm dialog changed")
        if point is None:
            self._dump(frame, "items_confirm_unclear")
            self.tapper.tap("confirm_x", CONFIRM_X_POINT)
            frame, ok = self._await(_bag_back)
            if not ok:
                return self._bail(frame, ItemsStatus.UNKNOWN, "no backpack after the confirm X")
            return self._close_bag(ItemsStatus.UNKNOWN, "the confirm button was unclear: X")
        log.info(format_event("items_confirm", item=item, x=point.x, y=point.y))
        self.tapper.tap("confirm_use", point)
        frame, ok = self._await(_bag_back)
        if not ok:
            return self._bail(frame, ItemsStatus.UNKNOWN, "after the confirm no backpack")
        if not use_seen(before, frame, slot):
            self._dump(frame, "items_unverified")
            why = "confirmed, but no new timer or count change under the slot"
            return self._close_bag(ItemsStatus.UNKNOWN, why)
        return self._close_bag(ItemsStatus.USED, "used (confirmed)")

    def look_bag(self) -> ItemsResult:
        """Open the backpack, hand its frame to ``on_bag``, close it. Never taps an item."""
        return self._run("backpack", self._look)

    def _look(self, result: ItemsResult) -> None:
        self._start()
        self.tapper.tap("bag_open", BACKPACK_POINT)
        frame, ok = self._await(bag_shown)
        if not ok:
            raise self._bail(frame, ItemsStatus.UNKNOWN, "the backpack did not open")
        if self._on_bag is not None:
            self._on_bag(frame)
        raise self._close_bag(ItemsStatus.NOTHING, "looked")

    # --- a treat ---------------------------------------------------------------------
    def use_treat(self, choose: Chooser) -> ItemsResult:
        return self._run("treat", lambda result: self._treat(choose, result))

    def _bar(self, frame: Frame) -> bool:
        return self._is_village(frame) and read_bar(frame) is not None

    def _close_box(self, status: ItemsStatus, why: str) -> _Done:
        self.tapper.tap("box", BOX_POINT)
        frame, home = self._await(self._home)
        if not home:
            self._dump(frame, "items_not_home")
            return _Done(ItemsStatus.NOT_HOME, "the treat bar did not close")
        return _Done(status, why)

    def _treat(self, choose: Chooser, result: ItemsResult) -> None:
        self._start()
        self.tapper.tap("box", BOX_POINT)
        frame, ok = self._await(self._bar)
        if not ok:
            self._dump(frame, "items_unknown")
            raise _Done(ItemsStatus.UNKNOWN, "the treat bar did not open")
        cards = read_bar(frame) or []
        card, lines = choose(cards)
        result.lines.extend(lines)
        for line in lines:
            log.info(format_event("items_treat") + f" - {line}")
        if card is None:
            raise self._close_box(ItemsStatus.NOTHING, "no treat to use now")
        result.what = f"treat {card.kind}"
        if self._dry_run:
            raise self._close_box(ItemsStatus.DRY_RUN, f"dry_run: {card.kind} not used")
        frame = self._device.screenshot()
        same = [
            other
            for other in (read_bar(frame) or [])
            if other.usable and other.kind == card.kind and abs(other.left - card.left) <= SAME_PX
        ]
        if not self._is_village(frame) or len(same) != 1 or same[0].use_point is None:
            self._dump(frame, "items_unknown")
            raise _Done(ItemsStatus.UNKNOWN, "the card changed before Use")
        self.tapper.tap("treat_use", same[0].use_point)
        frame, ok = self._await(lambda shot: self._is_village(shot) or _treat_window(shot))
        if ok and not self._is_village(frame) and _treat_window(self._device.screenshot()):
            # Some treats ("Clan Castle Slice", live 24.12.) ask once more in a window.
            self.tapper.tap("item_use", USE_POINT)
            frame, ok = self._await(self._is_village)
        if not ok or not self._is_village(frame):
            self._dump(frame, "items_unknown")
            raise _Done(ItemsStatus.UNKNOWN, "after Use the village is not shown")
        if read_bar(frame) is None:
            raise _Done(ItemsStatus.USED, "used (the bar closed itself)")
        raise self._close_box(ItemsStatus.USED, "used")


def _treat_window(frame: Frame) -> bool:
    """The window of one treat: an X and "Use", no "Sell" and no item of the backpack."""
    return (
        dialog_shown(frame)
        and use_button(frame) is not None
        and not sell_button(frame)
        and dialog_title(frame) is None
    )


def _bag_back(frame: Frame) -> bool:
    return bag_shown(frame) and not confirm_shown(frame)


def _near(a: Point, b: Point) -> bool:
    return abs(a.x - b.x) <= SAME_PX and abs(a.y - b.y) <= SAME_PX
