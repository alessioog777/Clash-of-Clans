"""One call of the Builder's Apprentice: assign him to the busy upgrade that ends first.

From the plain village (or the open builder menu, or his open dialog):

1. Open the builder menu (``MenuTapper.open_menu``: the builder face, nothing selected).
2. On two looks the label beside the menu reads "Available" with his face at the same
   place: tap the face. Anything else (his "Unlock", another label): not ready, the menu
   is closed by its X.
3. His dialog on two looks: "Ready to work!" (never "Time left:"), the rows with a lit
   "Assign"; the row whose timer ends first is the same on both (place, minutes within
   one). Only rows fully visible are read: the list is never scrolled.
4. Tap that row's "Assign" (inside the list's button column, far from "Upgrade <gems>").
5. The popup "Speed up ...?" with the green "Confirm" (his face, no gem) on two looks at
   the same place: tap "Confirm", once. "Keep assigned until upgrade is complete." is
   never touched.
6. Proven: his dialog shows "Job in progress" or "Time left:" (also straight after the
   "Assign" when no popup comes: assigned, no Confirm sent). Then his dialog's X, the
   menu's X, and the plain village.

Every input goes through ``_tap``: one per kind and call, inside the kind's band, never
on the gem button (``apprentice_vision.GEM_BUTTON``). A refusal saves the frame, closes
what is open by its X (popup, dialog, menu) and ends the call (``REFUSED``: the routine
backs off). Only a "Confirm" sent but not proven is ``DANGER`` (the routine stops). With a
dry-run device the first input is logged and the call ends (``DRY_RUN``).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

from cocbot.apprentice_vision import (
    AREAS,
    ASSIGN_AREA,
    GEM_BUTTON,
    AssignRow,
    assign_rows,
    available_face,
    confirm_button,
    dialog_shown,
    found,
    ready,
    soonest,
    working,
)
from cocbot.device import Device, sends_input
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Point, Region
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_vision import is_builder_menu
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.apprentice")

# Pause between two looks and after a tap, in seconds.
LOOK_S = 0.4
AFTER_TAP_S = 1.0
# A target found on both looks lies this close to itself.
SAME_PX = 3
# The bands each input may land in (the gem button is refused for every kind).
BANDS: dict[str, Region] = {
    "face": AREAS["face"],
    "assign": ASSIGN_AREA,
    "confirm": AREAS["confirm"],
    "dialog_x": AREAS["dialog_x"],
    "popup_x": AREAS["popup_x"],
}

Saver = Callable[[Frame, str], None]


class Status(Enum):
    ASSIGNED = "assigned"
    NOT_READY = "not_ready"
    SKIPPED = "skipped"
    DRY_RUN = "dry_run"
    REFUSED = "refused"
    DANGER = "danger"


@dataclass
class ApprenticeResult:
    status: Status
    reason: str = ""
    # Minutes left on the row he was assigned to.
    minutes: int | None = None
    taps: list[str] = field(default_factory=list)


class _Stop(Exception):
    """Ends the call with ``result``."""

    def __init__(self, status: Status, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> Point:
    """``point`` when an input of ``kind`` may go there; else ``UpgradeError``."""
    band = BANDS.get(kind)
    if band is None:
        raise UpgradeError(f"the apprentice has no input kind {kind!r}")
    if _inside(point, GEM_BUTTON):
        raise UpgradeError(f"{kind}: ({point.x}, {point.y}) lies on the gem button")
    if not _inside(point, band):
        raise UpgradeError(f"{kind}: ({point.x}, {point.y}) is outside its band")
    return point


def _same(a: Point, b: Point) -> bool:
    return abs(a.x - b.x) <= SAME_PX and abs(a.y - b.y) <= SAME_PX


class ApprenticeFlow:
    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        save: Saver,
        wait_s: float,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._sleep = sleep
        self._clock = clock
        self._save = save
        self._wait_s = wait_s
        self._menu = MenuTapper(device, classifier, clock)
        self._used: set[str] = set()
        self.taps: list[str] = []

    # -- looking ---------------------------------------------------------------------

    def _shot(self) -> Frame:
        return self._device.screenshot()

    def _screen(self, frame: Frame) -> Screen:
        return self._classifier.classify(frame).screen

    def _menu_open(self, frame: Frame) -> bool:
        return self._screen(frame) is Screen.BUILDER_MENU and is_builder_menu(frame)

    def _popup(self, frame: Frame) -> bool:
        return found(frame, "speed_up") is not None and found(frame, "popup_x") is not None

    def _popup_x(self, frame: Frame) -> Point | None:
        return found(frame, "popup_x") if self._popup(frame) else None

    def _dialog_x(self, frame: Frame) -> Point | None:
        return found(frame, "dialog_x") if dialog_shown(frame) else None

    def _proven(self, frame: Frame) -> bool:
        return dialog_shown(frame) and working(frame)

    def _wait(self, shown: Callable[[Frame], bool]) -> Frame | None:
        """The first frame within ``wait_s`` on which ``shown`` holds."""
        deadline = self._clock() + self._wait_s
        while True:
            frame = self._shot()
            if shown(frame):
                return frame
            if self._clock() >= deadline:
                return None
            self._sleep(LOOK_S)

    def _twice(self, locate: Callable[[Frame], Point | None], what: str) -> Point:
        """Where ``locate`` finds the target on two fresh looks at the same place."""
        first = locate(self._shot())
        self._sleep(LOOK_S)
        second = locate(self._shot())
        if first is None or second is None or not _same(first, second):
            self._refuse(f"{what} is not seen at one place on two looks", f"apprentice_{what}")
        assert second is not None
        return second

    # -- sending ---------------------------------------------------------------------

    def _tap(self, kind: str, point: Point) -> None:
        point = check_point(kind, point)
        if kind in self._used:
            raise UpgradeError(f"the apprentice call has sent its {kind!r} already")
        self._used.add(kind)
        self._device.tap(point)
        self.taps.append(kind)
        live = sends_input(self._device)
        event = "apprentice_tap" if live else "apprentice_would_tap"
        log.info(format_event(event, kind=kind, x=point.x, y=point.y))
        if not live:
            raise _Stop(Status.DRY_RUN, f"would tap {kind} at ({point.x}, {point.y})")
        self._sleep(AFTER_TAP_S)

    def _refuse(self, why: str, label: str, frame: Frame | None = None) -> None:
        self._save(frame if frame is not None else self._shot(), label)
        raise _Stop(Status.REFUSED, why)

    # -- the call --------------------------------------------------------------------

    def run(self) -> ApprenticeResult:
        result = ApprenticeResult(Status.ASSIGNED)
        try:
            result.minutes = self._assign()
        except _Stop as stop:
            result.status, result.reason = stop.status, stop.reason
        except UpgradeError as exc:
            result.status, result.reason = Status.REFUSED, " ".join(str(exc).split())
        if result.status not in (Status.SKIPPED, Status.DRY_RUN):
            why = self._close_all()
            if why and result.status in (Status.ASSIGNED, Status.NOT_READY):
                result.reason = f"{result.reason}; {why}" if result.reason else why
                if result.status is Status.NOT_READY:
                    result.status = Status.REFUSED
        result.taps = list(self.taps)
        log.info(
            format_event(
                "apprentice_done",
                status=result.status.value,
                minutes=result.minutes,
                reason=result.reason or "-",
            )
        )
        return result

    def _assign(self) -> int:
        frame = self._shot()
        if not dialog_shown(frame):
            self._to_menu(frame)
            face = self._face()
            self._tap("face", face)
            if self._wait(dialog_shown) is None:
                self._refuse("his dialog did not open", "apprentice_no_dialog")
        row = self._choose()
        self._tap("assign", row.button)
        shown = self._wait(lambda f: confirm_button(f) is not None or self._proven(f))
        if shown is None:
            self._refuse("no Speed up popup with a green Confirm", "apprentice_no_popup")
        assert shown is not None
        if confirm_button(shown) is None:
            # The Assign gave him the job at once (no popup): proven like a Confirm.
            log.info(format_event("apprentice_assigned_without_popup", y=row.button.y))
            return row.minutes or 0
        confirm = self._twice(confirm_button, "confirm")
        self._tap("confirm", confirm)
        if self._wait(self._proven) is None:
            self._save(self._shot(), "apprentice_unproven")
            raise _Stop(Status.DANGER, "no job in progress after the Confirm")
        return row.minutes or 0

    def _to_menu(self, frame: Frame) -> None:
        if self._menu_open(frame):
            return
        if self._screen(frame) is not Screen.VILLAGE:
            raise _Stop(Status.SKIPPED, f"the screen is {self._screen(frame).value}")
        outcome = self._menu.open_menu()
        if outcome.sent:
            self.taps.append("menu_open")
        if not sends_input(self._device) and outcome.sent:
            raise _Stop(Status.DRY_RUN, "would open the builder menu")
        if not outcome.sent:
            raise _Stop(Status.SKIPPED, f"the menu was not opened: {outcome.why}")
        if self._wait(self._menu_open) is None:
            self._refuse("the builder menu did not open", "apprentice_no_menu")

    def _face(self) -> Point:
        first = self._shot()
        self._sleep(LOOK_S)
        second = self._shot()
        faces = [available_face(f) if self._menu_open(f) else None for f in (first, second)]
        if faces[0] is None or faces[1] is None:
            raise _Stop(Status.NOT_READY, "his label does not read Available")
        if not _same(faces[0], faces[1]):
            self._refuse("his face moved between two looks", "apprentice_face", second)
        return faces[1]

    def _read(self, frame: Frame) -> AssignRow:
        if not dialog_shown(frame):
            self._refuse("his dialog is not shown", "apprentice_dialog", frame)
        if working(frame) or not ready(frame):
            raise _Stop(Status.NOT_READY, "his dialog does not read Ready to work")
        rows = assign_rows(frame)
        row = soonest(rows)
        if row is None:
            self._refuse(f"no timer read on {len(rows)} Assign rows", "apprentice_rows", frame)
        assert row is not None
        return row

    def _choose(self) -> AssignRow:
        """The soonest row on two fresh looks: same place, minutes within one."""
        first = self._read(self._shot())
        self._sleep(LOOK_S)
        second = self._read(self._shot())
        if (
            not _same(first.button, second.button)
            or abs((first.minutes or 0) - (second.minutes or 0)) > 1
        ):
            self._refuse("the soonest row differs between two looks", "apprentice_choice")
        log.info(format_event("apprentice_choice", y=second.button.y, minutes=second.minutes))
        return second

    # -- closing ---------------------------------------------------------------------

    def _close_all(self) -> str:
        """Close the popup, his dialog and the menu, each by its X; "" once the village
        shows; else why not."""
        deadline = self._clock() + 3 * self._wait_s
        while True:
            frame = self._shot()
            try:
                if self._popup(frame) and "popup_x" not in self._used:
                    self._tap("popup_x", self._twice(self._popup_x, "popup_x"))
                    continue
                if dialog_shown(frame) and "dialog_x" not in self._used:
                    self._tap("dialog_x", self._twice(self._dialog_x, "dialog_x"))
                    continue
            except (_Stop, UpgradeError) as exc:
                return f"not closed: {exc}"
            screen = self._screen(frame)
            if screen is Screen.VILLAGE:
                return ""
            if screen is Screen.BUILDER_MENU and self._menu.remaining("menu_x") > 0:
                try:
                    outcome = self._menu.close_menu()
                except UpgradeError as exc:
                    return f"the menu stays open: {exc}"
                if outcome.sent:
                    self.taps.append("menu_x")
                    self._sleep(AFTER_TAP_S)
                    continue
            if self._clock() >= deadline:
                return f"the screen stayed {screen.value}"
            self._sleep(LOOK_S)
