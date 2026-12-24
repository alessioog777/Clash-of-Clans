"""What the three sources share: looking, tapping what was just seen, noting claims, home.

``Hand.press`` is the one way to tap: ``find`` must give the same point on two fresh frames
in a row, the second taken right before the tap. ``Hand.lost`` is the one way out of a
screen that is not what it should be: save it, close the pass or the profile when its red X
is seen, and prove the village; when that fails the call ends as ``stuck`` without another
input (the watchdog restarts a game that stays on an unknown screen).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import NoReturn

from cocbot.config import Config
from cocbot.device import Device
from cocbot.geometry import Frame, Point
from cocbot.obstacles_bar import bar_shown
from cocbot.rewards_layout import PASS_X_POINT, PROFILE_X_POINT
from cocbot.rewards_result import Refused, RewardEnd, RewardResult, RewardStatus
from cocbot.rewards_state import RewardLog
from cocbot.rewards_tap import RewardTapper
from cocbot.rewards_vision import Strip, pass_x_shown, profile_x_shown
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_tap import EITHER, OVERLAYS, UpgradeTapper

log = logging.getLogger("cocbot.rewards")

LOOK_S = 0.4
SAME_PX = 3
OPEN_S = 8.0
AIM_S = 3.0
REST_S = 5.0
SELECTED = "something is selected"
# These come and go (a disconnect, a popup, the reload after it): the call ends, the
# routine does not.
PASSING = OVERLAYS | {Screen.LOADING}

Saver = Callable[[Frame, str], None]
Finder = Callable[[Frame], Point | None]
ReadHud = Callable[[Frame], dict[str, int | None]]


@dataclass
class Hand:
    """One instance per call."""

    device: Device
    # Used for its looks and by the zoom-out only: every tap goes through ``tapper``.
    eyes: UpgradeTapper
    tapper: RewardTapper
    config: Config
    memory: RewardLog
    result: RewardResult
    read_hud: ReadHud
    save: Saver
    sleep: Callable[[float], None]
    clock: Callable[[], float]
    # True from a tap on the cart until a look shows no bar.
    selected: bool = False

    @property
    def dry(self) -> bool:
        return self.config.rewards.dry_run

    def left(self) -> int:
        """How many claims this call may still make."""
        cfg = self.config.rewards
        return min(
            cfg.max_per_call - len(self.result.claimed),
            cfg.max_per_day - self.memory.claimed_today(),
        )

    # -- looking -----------------------------------------------------------------------
    def shot(self) -> Frame:
        return self.device.screenshot()

    def village_problem(self, frame: Frame, *, selected: bool = False) -> str:
        """ "" when ``frame`` is the lit village with nothing over it and nothing selected
        (``selected``: with a bar open); else why not."""
        why = self.eyes.home(frame, selected=EITHER, view=False)
        if why:
            return why
        if bar_shown(frame) != selected:
            return "nothing is selected" if selected else SELECTED
        return ""

    def wait(self, check: Callable[[Frame], bool], timeout_s: float = OPEN_S) -> tuple[Frame, bool]:
        """Fresh frames until two in a row pass ``check`` (True) or the time is up. A frame
        that passes always gets its second look: on a busy computer one look can take longer
        than the whole time."""
        deadline = self.clock() + timeout_s
        hits = 0
        while True:
            frame = self.shot()
            hits = hits + 1 if check(frame) else 0
            if hits >= 2:
                return frame, True
            if hits == 0 and self.clock() >= deadline:
                return frame, False
            self.sleep(LOOK_S)

    def aim(self, find: Finder, timeout_s: float = AIM_S) -> Point | None:
        """The point ``find`` gives on two fresh frames in a row; the second is the last
        one taken, so the caller taps what was just seen."""
        deadline = self.clock() + timeout_s
        last: Point | None = None
        while True:
            point = find(self.shot())
            if point is not None and last is not None and near(point, last, SAME_PX):
                return point
            # A first sighting still gets its second look.
            if (point is None or last is not None) and self.clock() >= deadline:
                return None
            last = point
            self.sleep(LOOK_S)

    def rest(self, strip_of: Callable[[Frame], Strip]) -> Strip:
        """What scrolls, once two looks in a row show the same (or the time is up)."""
        deadline = self.clock() + REST_S
        last = strip_of(self.shot())
        while True:
            self.sleep(LOOK_S)
            now = strip_of(self.shot())
            if now.same(last) or self.clock() >= deadline:
                return now
            last = now

    # -- acting ------------------------------------------------------------------------
    def press(self, kind: str, find: Finder, *, claim: str = "") -> Point | None:
        """Tap what ``find`` sees twice (None: not seen, nothing sent). ``claim``: noted in
        the log file first; when that fails nothing is tapped."""
        point = self.aim(find)
        if point is None:
            return None
        if claim:
            try:
                self.memory.record(claim)
            except OSError as exc:
                self.lost(self.shot(), f"the log cannot be written: {exc}")
        self.tapper.tap(kind, point)
        return point

    def claimed(self, kind: str) -> None:
        self.result.claimed.append(kind)
        log.info(format_event("rewards_claimed", kind=kind, number=len(self.result.claimed)))

    def would_claim(self, kind: str, count: int = 1) -> None:
        self.result.would.extend([kind] * count)
        log.info(format_event("rewards_would_claim", kind=kind, count=count))

    # -- home --------------------------------------------------------------------------
    def close(self, kind: str, shown: Callable[[Frame], bool]) -> None:
        """Close the pass or the profile with its X and prove the village."""
        at = {"pass_x": PASS_X_POINT, "profile_x": PROFILE_X_POINT}[kind]
        if self.press(kind, lambda frame: at if shown(frame) else None) is None:
            self.lost(self.shot(), f"{kind}: the screen is not shown any more")
        frame, home = self.wait(lambda shot: not self.village_problem(shot))
        if not home:
            self.lost(frame, f"after {kind}: {self.village_problem(frame)}")

    def passing(self, why: str) -> None:
        """End the call as ``skipped`` when a popup or the loading screen is in the way."""
        if self.eyes.screen(self.shot()) in PASSING:
            raise RewardEnd(RewardStatus.SKIPPED, why)

    def lost(self, frame: Frame, why: str) -> NoReturn:
        """Leave a screen that is not what it should be (see the module)."""
        self.save(frame, "rewards_unexpected")
        log.warning(format_event("rewards_unexpected") + f" - {why}")
        for _ in range(2):
            self.passing(why)
            for kind, at, seen in (
                ("pass_x", PASS_X_POINT, pass_x_shown),
                ("profile_x", PROFILE_X_POINT, profile_x_shown),
            ):
                if self.tapper.left(kind) > 0 and seen(self.shot()):
                    find = lambda shot, at=at, seen=seen: at if seen(shot) else None  # noqa: E731
                    self.press(kind, find)
            _, home = self.wait(lambda shot: not self.village_problem(shot, selected=self.selected))
            if home:
                raise Refused(why)
        raise RewardEnd(RewardStatus.STUCK, f"{why}; the village did not come back")


def near(a: Point, b: Point, px: int) -> bool:
    return abs(a.x - b.x) <= px and abs(a.y - b.y) <= px
