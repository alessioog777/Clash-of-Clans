"""What every step of a trip shares: looking, and tapping what was just seen.

``NightHand.press`` is the one way to tap: ``find`` must give the same point on two fresh
frames in a row, the second taken right before the tap.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import NoReturn

from cocbot.device import Device
from cocbot.geometry import Frame, Point
from cocbot.night_config import NightConfig
from cocbot.night_result import NightEnd, NightResult, NightStatus
from cocbot.night_state import NightLog
from cocbot.night_tap import NightTapper
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_tap import OVERLAYS
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.night")

LOOK_S = 0.4
SAME_PX = 3
AIM_S = 3.0
OPEN_S = 8.0

Saver = Callable[[Frame, str], None]
Finder = Callable[[Frame], Point | None]


@dataclass
class NightHand:
    """One instance per trip."""

    device: Device
    tapper: NightTapper
    classifier: ScreenClassifier
    config: NightConfig
    memory: NightLog
    save: Saver
    sleep: Callable[[float], None]
    clock: Callable[[], float]
    result: NightResult = field(default_factory=NightResult)
    # The army may not be the wanted one any more: it is checked before the next battle.
    army_unsure: bool = False

    # -- looking -----------------------------------------------------------------------
    def frame(self) -> Frame:
        return self.device.screenshot()

    def screen(self, frame: Frame) -> Screen:
        return self.classifier.classify(frame).screen

    def wait(self, check: Callable[[Frame], bool], timeout_s: float = OPEN_S) -> tuple[Frame, bool]:
        """Fresh frames until two in a row pass ``check`` (True) or the time is up."""
        deadline = self.clock() + timeout_s
        hits = 0
        while True:
            frame = self.frame()
            hits = hits + 1 if check(frame) else 0
            if hits >= 2:
                return frame, True
            if hits == 0 and self.clock() >= deadline:
                return frame, False
            self.sleep(LOOK_S)

    def wait_screen(self, *screens: Screen, timeout_s: float = OPEN_S) -> tuple[Frame, bool]:
        return self.wait(lambda frame: self.screen(frame) in screens, timeout_s)

    def aim(self, find: Finder, timeout_s: float = AIM_S) -> Point | None:
        """The point ``find`` gives on two fresh frames in a row."""
        deadline = self.clock() + timeout_s
        last: Point | None = None
        while True:
            point = find(self.frame())
            if point is not None and last is not None and near(point, last, SAME_PX):
                return point
            # A first sighting still gets its second look.
            if (point is None or last is not None) and self.clock() >= deadline:
                return None
            last = point
            self.sleep(LOOK_S)

    # -- acting ------------------------------------------------------------------------
    def press(
        self,
        kind: str,
        find: Finder,
        *,
        before: Callable[[], None] | None = None,
        timeout_s: float = AIM_S,
    ) -> Point | None:
        """Tap what ``find`` sees twice (None: not seen, nothing sent). ``before`` runs
        between the last look and the tap; a file it cannot write keeps the tap back."""
        point = self.aim(find, timeout_s)
        if point is None:
            return None
        if before is not None:
            try:
                before()
            except OSError as exc:
                raise NightEnd(NightStatus.UNREADABLE, f"night.json: {exc}") from exc
        self.tapper.tap(kind, point)
        return point

    def close(self, kind: str, find: Finder, *screens: Screen) -> None:
        """Press the X that ``find`` sees and prove one of ``screens``; twice at most."""
        for _ in range(2):
            self.press(kind, find)
            if self.wait_screen(*screens)[1]:
                return
        self.lost(self.frame(), f"{kind}: the window did not close")

    def not_now(self, frame: Frame) -> Point | None:
        """The "Not now" of the window "Notifications" (never "Yes": a setting)."""
        seen = self.classifier.classify(frame)
        return seen.tap if seen.screen is Screen.NOTIFICATION_POPUP else None

    def note(self, text: str) -> None:
        """Something wanted that was left, and why."""
        if text not in self.result.notes:
            self.result.notes.append(text)
            log.info(format_event("night_note") + f" - {text}")

    def lost(self, frame: Frame, why: str) -> NoReturn:
        """The screen is not what it should be: save it and end the trip."""
        if self.screen(frame) in OVERLAYS:
            raise NightEnd(NightStatus.SKIPPED, why)
        self.save(frame, "night_unexpected")
        log.warning(format_event("night_unexpected") + f" - {why}")
        raise NightEnd(NightStatus.UNREADABLE, why)


def near(a: Point, b: Point, px: int) -> bool:
    return abs(a.x - b.x) <= px and abs(a.y - b.y) <= px
