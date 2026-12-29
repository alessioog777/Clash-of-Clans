"""One visit to the clan war: from the village to its screens and back. It never attacks.

``WarHand`` looks at both maps; ``war_list`` and ``war_target`` build their own ``visit`` on it.
The way: the war button, "View Map" when the result window is shown, the own map, the arrow
"Enemy", read, "Return Home". A visit may also begin on a war screen. ``WarHand.press`` is
the one way to tap: the finder must give the same point on two fresh frames in a row, the
second taken right before the tap. Whatever ends the visit once it has begun, the way home
is tried, and tried again after an error of the device; only a locked session or a minimized
window goes straight up, no input would arrive.

A map whose header has no name here is read as ``unknown`` and its frame is saved, as is every
screen that is not known. So is a map of a war that goes on without "War Spectator" on it: what
stands there for somebody who takes part was never seen.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot import scaled
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, VisionError, WindowMinimized
from cocbot.geometry import Frame, Point
from cocbot.handlers import DryRunDevice
from cocbot.night_hand import Finder, Saver, near
from cocbot.night_home import home_flow, sail_home
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import NOTHING, OVERLAYS, UpgradeTapper
from cocbot.vision import ScreenClassifier
from cocbot.war_layout import BASE_TAPS, FRAME
from cocbot.war_look import (
    WarLook,
    WarPhase,
    WarScreen,
    details_x,
    return_home,
    to_enemy,
    to_own,
    view_map,
    war_button,
    war_look,
    war_screen,
)
from cocbot.war_tap import TO_TOP, DryStop, WarError, WarTapper

log = logging.getLogger("cocbot.war")

LOOK_S = 0.4
SAME_PX = 3
AIM_S = 3.0
OPEN_S = 10.0
READ_S = 5.0
HOME_S = 20.0
# "Return Home" is repeated only after a time no frozen game was seen to need: a second tap
# that arrives late would meet "Battle", which stands at the same place in the village.
LEAVE_S = 25.0
# How long the village must stay when a tap may still take effect.
STAY_S = 15.0
# So often the way home is begun when the device fails on it, and the pause before.
HOME_TRIES = 3
AGAIN_S = 2.0
MAX_STEPS = 8
MAPS = (WarScreen.MAP_OWN, WarScreen.MAP_ENEMY)
GOING_ON = (WarPhase.PREPARATION, WarPhase.BATTLE)


class WarStatus(StrEnum):
    # The enemy map was read, and the village is back.
    DONE = "done"
    # A dry-run device logged the first tap: nothing was sent.
    DRY = "dry_run"
    # The village shows no war button: nothing was tapped.
    NO_BUTTON = "no_button"
    # What should be read or tapped was not certain; the village is back.
    UNREADABLE = "unreadable"
    # A popup of the game came between; nothing was tapped, or the village is back.
    SKIPPED = "skipped"
    # The user asked for a stop; the village is back.
    STOPPED = "stopped"
    # The way back to the village was not found.
    STUCK = "stuck"
    # A tap was refused by the tapper: a mistake of the routine.
    LOST = "lost"


STOPS = frozenset({WarStatus.STUCK, WarStatus.LOST})


@dataclass
class WarResult:
    status: WarStatus = WarStatus.UNREADABLE
    reason: str = ""
    # The result window of an ended war was shown on the way.
    results: bool = False
    own: WarLook | None = None
    enemy: WarLook | None = None
    taps: tuple[str, ...] = ()


class WarEnd(Exception):
    """Ends the visit from inside a step (the way home is still taken)."""

    def __init__(self, status: WarStatus, reason: str = "") -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass
class WarHand:
    """One instance per visit. ``home_problem``: "" when the frame is the plain, lit home
    village with nothing over it, else why not."""

    device: Device
    tapper: WarTapper
    classifier: ScreenClassifier
    home_problem: Callable[[Frame], str]
    save: Saver
    sleep: Callable[[float], None]
    clock: Callable[[], float]
    result: WarResult = field(default_factory=WarResult)
    # A war screen was seen in this visit.
    arrived: bool = False
    # Whether the user asked for a stop or a pause. The way home is always finished.
    halt: Callable[[], bool] = lambda: False
    # Takes the boat home from the night village: "" once it is there, else why not.
    from_night: Callable[[], str] = lambda: "there is no way home from the night village"

    # -- looking -----------------------------------------------------------------------
    def wait(self, check: Callable[[Frame], bool], timeout_s: float) -> tuple[Frame, bool]:
        """Fresh frames until two in a row pass ``check`` (True) or the time is up."""
        deadline = self.clock() + timeout_s
        hits = 0
        while True:
            frame = self.device.screenshot()
            hits = hits + 1 if check(frame) else 0
            if hits >= 2:
                return frame, True
            if hits == 0 and self.clock() >= deadline:
                return frame, False
            self.sleep(LOOK_S)

    def aim(self, find: Finder) -> Point | None:
        """The point ``find`` gives on two fresh frames in a row."""
        deadline = self.clock() + AIM_S
        last: Point | None = None
        while True:
            point = find(self.device.screenshot())
            if point is not None and last is not None and near(point, last, SAME_PX):
                return point
            # A first sighting still gets its second look.
            if (point is None or last is not None) and self.clock() >= deadline:
                return None
            last = point
            self.sleep(LOOK_S)

    def read(self) -> tuple[Frame, WarLook | None]:
        """What two frames in a row say alike. A map that is still being drawn says less, so
        a header or bases that were not read get ``READ_S``."""
        deadline = self.clock() + READ_S
        last: WarLook | None = None
        while True:
            frame = self.device.screenshot()
            look = war_look(frame)
            same = look is not None and look == last
            if same and (_whole(look) or self.clock() >= deadline):
                return frame, look
            # Two frames in a row that differ until long after the time: nothing is certain.
            if not same and self.clock() >= deadline + READ_S:
                return frame, None
            last = look
            self.sleep(LOOK_S)

    # -- acting ------------------------------------------------------------------------
    def check_halt(self) -> None:
        if self.halt():
            raise WarEnd(WarStatus.STOPPED, "asked to stop")

    def press(self, kind: str, find: Finder) -> bool:
        """Tap what ``find`` sees twice. False: not seen, nothing sent."""
        point = self.aim(find)
        if point is None:
            return False
        self.tapper.tap(kind, point)
        return True

    def map_to_top(self) -> None:
        """On the Battle Day the enemy map opens at the "Recommended target". Drag it until a
        base is read whose place is known; that is so at its top only."""

        def at_top(shot: Frame) -> bool:
            look = war_look(shot)
            return look is not None and any(base.number in BASE_TAPS for base in look.bases)

        while True:
            frame, there = self.wait(at_top, AIM_S)
            if there or war_screen(frame) is not WarScreen.MAP_ENEMY:
                return
            if self.tapper.left(TO_TOP) <= 0:
                return
            self.check_halt()
            self.tapper.swipe_map()

    def lost(self, frame: Frame, why: str) -> WarEnd:
        """What to raise when the screen is not what it should be; the frame is saved."""
        if self.classifier.classify(frame).screen in OVERLAYS:
            return WarEnd(WarStatus.SKIPPED, why)
        self.save(frame, "war_unexpected")
        log.warning(format_event("war_unexpected") + f" - {why}")
        return WarEnd(WarStatus.UNREADABLE, why)

    def keep_unknown(self, frame: Frame, look: WarLook) -> None:
        """Save a map whose header says something no picture has shown yet."""
        if look.screen not in MAPS:
            return
        if look.phase is WarPhase.UNKNOWN:
            self.save(frame, "war_phase")
        elif look.phase in GOING_ON and look.spectator is None:
            self.save(frame, "war_part")

    def village_button(self, frame: Frame) -> Point | None:
        """The war button, only while this very frame is the plain village."""
        button = war_button(frame)
        return None if button is None or self.home_problem(frame) else button

    # -- the visit ---------------------------------------------------------------------
    def run(self) -> WarResult:
        result = self.result
        away = False
        broken: BotError | None = None
        try:
            self.check_halt()
            first = self.device.screenshot()
            if type(self) is not WarHand:
                # Of the ways to a single base a 16:9 screen has shown the maps, a panel after
                # the war and the scout view. Not seen, and one is on each way: the War Details,
                # the scrolled profile of a member and a panel while the war goes on.
                scaled.require_usual("the bases of the clan war")
            away = self.arrived = war_look(first) is not None
            if not away:
                if self._screen(first) in NIGHT_SCREENS:
                    self._leave_night()
                self._open()
            self.visit()
            result.status = WarStatus.DONE
        except DryStop as stop:
            # Nothing was sent, so there is no way to go back.
            result.status, result.reason = WarStatus.DRY, f"the first tap: {stop}"
            return self._done()
        except WarEnd as end:
            result.status, result.reason = end.status, end.reason
        except WarError as exc:
            result.status, result.reason = WarStatus.LOST, str(exc)
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            broken = exc
        if away or self.tapper.sent:
            failed = self._home()
            broken = broken or failed
        self._done()
        if broken is not None:
            raise broken
        return result

    def _leave_night(self) -> None:
        why = self.from_night()
        if why:
            raise WarEnd(WarStatus.STUCK, why)
        self.check_halt()
        # The village has just come up: what still moves over it gets its time.
        self.wait(lambda shot: not self.home_problem(shot), OPEN_S)

    def _open(self) -> None:
        """From the village to the first war screen."""
        frame = self.device.screenshot()
        why = self.home_problem(frame)
        if why:
            popup = self.classifier.classify(frame).screen in OVERLAYS
            status = WarStatus.SKIPPED if popup else WarStatus.UNREADABLE
            raise WarEnd(status, f"the plain village is not shown: {why}")
        for attempt in range(2):
            if not self.press("war_button", self.village_button):
                if attempt == 0:
                    raise WarEnd(WarStatus.NO_BUTTON, "the village shows no war button")
                break
            frame, there = self.wait(lambda shot: war_look(shot) is not None, OPEN_S)
            if there:
                self.arrived = True
                return
        raise self.lost(self.device.screenshot(), "the war button led to no known war screen")

    def visit(self) -> None:
        """What is done between arriving and going home. A subclass has its own."""
        result = self.result
        for _ in range(MAX_STEPS):
            frame, look = self.read()
            if look is None:
                raise self.lost(frame, "the war screen cannot be read")
            self.keep_unknown(frame, look)
            kind, find = "details_x", details_x
            if look.screen is WarScreen.RESULTS:
                result.results = True
                kind, find = "view_map", view_map
            elif look.screen is WarScreen.MAP_OWN:
                result.own = look
                kind, find = "to_enemy", to_enemy
            elif look.screen is WarScreen.MAP_ENEMY:
                result.enemy = look
                kind, find = "to_own", to_own
            if result.own is not None and result.enemy is not None:
                return
            if self.tapper.left(kind) <= 0 or not self.press(kind, find):
                raise self.lost(self.device.screenshot(), f"{kind}: no way on")
            before = look.screen
            self.wait(lambda shot, at=before: _moved(shot, at), OPEN_S)
        raise self.lost(self.device.screenshot(), "the maps were not both reached")

    # -- home --------------------------------------------------------------------------
    def _home(self) -> BotError | None:
        """Back to the village; not there is worse than how the visit itself ended. Returns
        the error of the device that kept it from getting there."""
        failed: BotError | None = None
        for attempt in range(HOME_TRIES):
            if attempt:
                self.sleep(AGAIN_S)
            try:
                why = self._way_home()
                if why:
                    why += self._stuck_on()
                failed = None
                break
            except DryStop:
                return None
            except (SessionLocked, WindowMinimized):
                raise
            except WarError as exc:
                why, failed = str(exc), None
                break
            except BotError as exc:
                why, failed = f"the way back to the village failed: {exc}", failed or exc
                log.warning(format_event("war_home_error", attempt=attempt + 1) + f" - {exc}")
        if why:
            result = self.result
            if result.status is not WarStatus.LOST:
                result.status = WarStatus.STUCK
            result.reason = "; ".join(part for part in (result.reason, why) if part)
        return failed

    def _stuck_on(self) -> str:
        frame = self.device.screenshot()
        if self.classifier.classify(frame).screen in OVERLAYS:
            return " (a popup is shown)"
        self.save(frame, "war_stuck")
        return ""

    def _late(self) -> bool:
        """Whether a tap that was sent may still take effect: the war button led nowhere, or
        "Return Home" was sent twice."""
        sent = self.tapper.sent
        return ("war_button" in sent and not self.arrived) or sent.count("return_home") > 1

    def _stays(self, check: Callable[[Frame], bool], for_s: float) -> bool:
        """Whether every frame passes ``check`` for so long."""
        until = self.clock() + for_s
        while self.clock() < until:
            self.sleep(LOOK_S)
            if not check(self.device.screenshot()):
                return False
        return True

    def called_away(self, _frame: Frame) -> bool:
        """Whether something shows that matters more than the way home, which then ends."""
        return False

    def _way_home(self) -> str:
        """ "" once the village is proven on two looks, else why not."""
        village = lambda shot: self._screen(shot) is Screen.VILLAGE  # noqa: E731
        settled = lambda shot: (  # noqa: E731
            village(shot) or _way_out(shot) is not None or self.called_away(shot)
        )
        for _ in range(MAX_STEPS):
            frame, known = self.wait(settled, HOME_S)
            if not known or self.called_away(frame):
                break
            if village(frame):
                if not self._late() or self._stays(village, STAY_S):
                    return ""
                continue
            kind, find = _way_out(frame) or ("return_home", return_home)
            if self.tapper.left(kind) <= 0:
                break
            if self.press(kind, find):
                # The village needs a moment; the button may still be drawn until then.
                self.wait(lambda shot, find=find: find(shot) is None, LEAVE_S)
        return "the way back to the village was not found"

    def _screen(self, frame: Frame) -> Screen:
        return self.classifier.classify(frame).screen

    def _done(self) -> WarResult:
        result = self.result
        result.taps = tuple(self.tapper.sent)
        log.info(
            format_event("war_visit", status=result.status.value, inputs=len(result.taps))
            + (f" - {result.reason}" if result.reason else "")
        )
        return result


def _whole(look: WarLook) -> bool:
    """Nothing is missing that another look might still show."""
    if look.screen not in MAPS:
        return True
    if look.phase is WarPhase.UNKNOWN:
        return False
    if look.phase in GOING_ON and look.spectator is None:
        return False  # the words may still be fading in
    return look.screen is WarScreen.MAP_OWN or bool(look.bases)


def _moved(frame: Frame, before: WarScreen) -> bool:
    look = war_look(frame)
    return look is not None and look.screen is not before


def _way_out(frame: Frame) -> tuple[str, Finder] | None:
    """The one tap that leads towards the village from this frame."""
    if details_x(frame) is not None:
        return "details_x", details_x
    if return_home(frame) is not None:
        return "return_home", return_home
    return None


def make_war_hand[H: WarHand](
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    *,
    dry_run: bool,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    kind: type[H] = WarHand,  # type: ignore[assignment]
    **more: object,
) -> H:
    """The hand of class ``kind``; ``more`` are the fields it has besides those of ``WarHand``."""
    if config.size != FRAME:
        raise VisionError(f"the clan war is known on {FRAME} frames only, not {config.size}")
    if dry_run:
        device = DryRunDevice(device)
    files = load_upgrade_files(config)
    # Only its look at the plain village is used; it taps and buys nothing.
    eyes = UpgradeTapper(device, classifier, files.layout, files.village.collect, clock, cost_cap=0)
    flow = home_flow(config, classifier, sleep, clock)
    if flow is not None:
        more.setdefault(
            "from_night",
            lambda: sail_home(flow, device, sleep, more.get("halt", lambda: False)),  # type: ignore[arg-type]
        )
    return kind(
        device=device,
        tapper=WarTapper(device, sleep),
        classifier=classifier,
        home_problem=lambda frame: eyes.home(frame, selected=NOTHING, view=False),
        save=save,
        sleep=sleep,
        clock=clock,
        **more,  # type: ignore[arg-type]
    )
