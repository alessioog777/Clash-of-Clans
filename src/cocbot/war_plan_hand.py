"""The way to the pictures the war planner needs: the profile of the member the user picked and
the scout picture of the enemy base the user picked. Then back to the village.

Our map, any base of ours, "Scout", the orange arrows to the member's number, the small blue
button right of the name, the profile scrolled, its X, "War Map"; the same on the enemy's side
without a profile. Every number is read before the picture is used, so a tap too many cannot
give the advice of another player.

``PlanTapper`` has a kind for each of these buttons only. No kind reaches "Attack!", "Add Friend",
the chat or a request. "Scout" is pressed once per opened panel and beside the place where the
view behind it has "Attack!" (``war_scout_look``).

**Built from pictures and tested with a drawn game only**: no live run has gone this way yet.
On the Preparation Day the panel of an enemy base was seen, that of one of ours was not: when it
has no "Scout" where the enemy's has it, the visit ends without a plan.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from cocbot import profile_layout
from cocbot.config import Config
from cocbot.device import Device
from cocbot.events import format_event
from cocbot.geometry import Frame, Point, Region
from cocbot.night_hand import Finder, Saver
from cocbot.profile_units import read_profile, scrolled
from cocbot.vision import ScreenClassifier
from cocbot.war_hand import LEAVE_S, OPEN_S, WarEnd, WarHand, WarStatus, make_war_hand
from cocbot.war_layout import BASE_TAPS, PANEL_FORBIDDEN
from cocbot.war_look import WarScreen, details_x, to_enemy, to_own, view_map, war_look, war_screen
from cocbot.war_scout_look import (
    ATTACK,
    ScoutView,
    arrow,
    profile_icon,
    profile_x,
    scout_alone,
    scout_button,
    scout_view,
    war_map,
)
from cocbot.war_tap import WarError, WarTapper

log = logging.getLogger("cocbot.war")

# The middle of three bases of our map, as it stands when it opens (25.12.2026).
OWN_TAPS = {1: Point(385, 315), 2: Point(598, 342), 3: Point(820, 350)}
SCOUT_S = 25.0
SETTLE_S = 1.5
# A profile is seen whole after two swipes; two more for swipes that moved it less.
SWIPES = 4
SWIPE = "profile_swipe"
# So often in a row an arrow may lead nowhere.
MISSES = 2
OUT_STEPS = 6


@dataclass(frozen=True)
class PlanKind:
    band: Region
    budget: int


def _around(point: Point, half: int) -> Region:
    return Region(point.x - half, point.y - half, 2 * half, 2 * half)


PLAN_KINDS: Mapping[str, PlanKind] = {
    **{f"own_base_{n}": PlanKind(_around(point, 6), 1) for n, point in OWN_TAPS.items()},
    "own_scout": PlanKind(Region(580, 709, 42, 8), 1),
    "enemy_scout": PlanKind(Region(702, 666, 20, 20), 1),
    # On the Preparation Day, once on each map.
    "early_scout": PlanKind(Region(552, 612, 20, 16), 2),
    "scout_left": PlanKind(Region(424, 664, 24, 28), 60),
    "scout_right": PlanKind(Region(746, 664, 24, 28), 60),
    "profile_icon": PlanKind(Region(108, 30, 306, 20), 2),
    "profile_x": PlanKind(Region(1044, 71, 30, 30), 4),
    "war_map": PlanKind(Region(50, 656, 48, 52), 4),
}


# "Attack!" of the scout view and of both panels, and a button of the profile.
NEVER = (
    ATTACK,
    PANEL_FORBIDDEN["Attack!"],
    PANEL_FORBIDDEN["Attack! (Battle Day)"],
    profile_layout.ADD_FRIEND,
)


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_plan_point(kind: str, point: Point) -> None:
    """``WarError`` unless a tap of ``kind`` may go to ``point``."""
    rule = PLAN_KINDS[kind]
    if any(_inside(point, area) for area in NEVER):
        raise WarError(f"{kind}: point ({point.x}, {point.y}) lies in a forbidden area")
    if not _inside(point, rule.band):
        raise WarError(f"{kind}: point ({point.x}, {point.y}) is outside its band")


class PlanTapper(WarTapper):
    def __init__(self, device: Device, sleep: Callable[[float], None]) -> None:
        super().__init__(device, sleep)
        self._budgets |= {SWIPE: SWIPES, **{name: k.budget for name, k in PLAN_KINDS.items()}}

    def tap(self, kind: str, point: Point) -> None:
        if kind not in PLAN_KINDS:
            super().tap(kind, point)
            return
        check_plan_point(kind, point)
        self._spend(kind)
        log.info(format_event("war_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(point)
        self._after(kind)

    def swipe_profile(self) -> None:
        """One swipe up the open profile. That it is open is the caller's look."""
        self._spend(SWIPE)
        start, end = profile_layout.SWIPE
        log.info(format_event("war_swipe", x=start.x, y=start.y, to=end.y))
        self._device.swipe(start, end)
        self._after(SWIPE)


def _scouts(own: bool) -> dict[str, Finder]:
    """The kinds of "Scout" a panel of this map may have."""
    return {
        "own_scout" if own else "enemy_scout": lambda frame: scout_button(frame, own),
        "early_scout": scout_alone,
    }


def _base(kind: str, number: int) -> Finder:
    """Where a base of the shown map is tapped, while no panel is open."""
    own = kind == "own_base"
    screen = WarScreen.MAP_OWN if own else WarScreen.MAP_ENEMY

    def find(frame: Frame) -> Point | None:
        if war_screen(frame) is not screen:
            return None
        if any(scout(frame) is not None for scout in _scouts(own).values()):
            return None
        return (OWN_TAPS if own else BASE_TAPS)[number]

    return find


def _arrow(right: bool, number: int) -> Finder:
    """The arrow, only while the view still shows ``number``."""

    def find(frame: Frame) -> Point | None:
        view = scout_view(frame)
        return arrow(frame, right) if view is not None and view.number == number else None

    return find


@dataclass
class PlanHand(WarHand):
    """``member`` and ``enemy`` are the user's picks; None leaves that side out."""

    member: int | None = None
    enemy: int | None = None
    # What the visit is for: the frames of the profile and the one of the enemy base.
    profile: list[Frame] = field(default_factory=list)
    base: Frame | None = None

    @property
    def plan_tapper(self) -> PlanTapper:
        assert isinstance(self.tapper, PlanTapper)
        return self.tapper

    def visit(self) -> None:
        if self.member is not None:
            self._map(WarScreen.MAP_OWN)
            self._scout(True, self.member)
            self._read_profile()
            self._leave_view()
        if self.enemy is not None:
            self._map(WarScreen.MAP_ENEMY)
            self.base = self._scout(False, self.enemy)

    # -- the maps ------------------------------------------------------------------------
    def _map(self, wanted: WarScreen) -> None:
        """To one of the two maps, from any screen of the war."""
        ways: dict[WarScreen, tuple[str, Finder]] = {
            WarScreen.RESULTS: ("view_map", view_map),
            WarScreen.DETAILS: ("details_x", details_x),
            WarScreen.MAP_OWN: ("to_enemy", to_enemy),
            WarScreen.MAP_ENEMY: ("to_own", to_own),
        }
        for _ in range(OUT_STEPS):
            self.check_halt()
            frame, there = self.wait(lambda shot: war_look(shot) is not None, OPEN_S)
            screen = war_screen(frame)
            if not there or screen is None:
                raise self.lost(frame, "no known war screen is shown")
            if screen is wanted:
                return
            kind, find = ways[screen]
            if self.tapper.left(kind) <= 0 or not self.press(kind, find):
                raise self.lost(self.device.screenshot(), f"{kind}: no way on")
            self.wait(lambda shot, at=screen: war_screen(shot) not in (None, at), OPEN_S)
        raise self.lost(self.device.screenshot(), f"the map {wanted.value} was not reached")

    def _scout(self, own: bool, number: int) -> Frame:
        """Open a base of the shown map with "Scout" and go to ``number``."""
        prefix, scouts = "own_base" if own else "base", _scouts(own)
        if not own:
            self.map_to_top()
        for near in sorted(OWN_TAPS if own else BASE_TAPS, key=lambda n: abs(n - number)):
            self.check_halt()
            if not self.press(f"{prefix}_{near}", _base(prefix, near)):
                continue
            frame, open_ = self.wait(
                lambda shot: any(find(shot) is not None for find in scouts.values()), OPEN_S
            )
            if open_:
                break
        else:
            raise self.lost(self.device.screenshot(), "the panel of a base did not open")
        self.check_halt()
        kind = next(name for name, find in scouts.items() if find(frame) is not None)
        if not self.press(kind, scouts[kind]):
            raise self.lost(self.device.screenshot(), "the button Scout is not certain")
        return self._reach(number)

    # -- the scout view --------------------------------------------------------------------
    def _view(self, other_than: int | None = None) -> tuple[Frame, ScoutView]:
        """The view once two frames in a row show one number (not ``other_than``, unless that
        stays until the time is up)."""
        last: list[int | None] = [None]

        def steady(shot: Frame) -> bool:
            view = scout_view(shot)
            number = None if view is None else view.number
            same = number is not None and number == last[0] and number != other_than
            last[0] = number
            return same

        frame, _ = self.wait(steady, SCOUT_S if other_than is None else OPEN_S)
        view = scout_view(frame)
        if view is None or view.number is None or view.total is None:
            raise self.lost(frame, "the scout view cannot be read")
        return frame, view

    def _reach(self, number: int) -> Frame:
        """Arrow by arrow to ``number``, the shorter way round. The arrows go round at the ends:
        on base 1 of 15 both were orange. Which way the right one counts is seen, not assumed."""
        frame, view = self._view()
        forward, misses = 1, 0
        while view.number != number:
            assert view.number is not None and view.total is not None
            at, total = view.number, view.total
            if number > total:
                raise WarEnd(WarStatus.UNREADABLE, f"this war has only {total} bases")
            ahead = (number - at) % total
            right = (ahead <= total / 2) == (forward == 1)
            kind = "scout_right" if right else "scout_left"
            self.check_halt()
            if self.tapper.left(kind) <= 0 or not self.press(kind, _arrow(right, at)):
                raise self.lost(frame, f"no arrow leads on from number {at}")
            frame, view = self._view(other_than=at)
            misses = misses + 1 if view.number == at else 0
            if misses >= MISSES:
                raise self.lost(frame, f"the arrow does not leave number {at}")
            step = ((view.number or 0) - at) % total
            if step in (1, total - 1) and total > 2:
                forward = 1 if (step == 1) == right else -1
            elif step:
                raise self.lost(frame, f"number {view.number} came after {at}")
        # Buildings may still be drawn; the number is read again on the frame that is kept.
        self.sleep(SETTLE_S)
        frame, view = self._view()
        if view.number != number:
            raise self.lost(frame, f"number {view.number} is shown instead of {number}")
        return frame

    def _leave_view(self) -> None:
        if not self.press("war_map", war_map):
            raise self.lost(self.device.screenshot(), "the button War Map is not certain")
        self.wait(lambda shot: war_look(shot) is not None, LEAVE_S)

    # -- the profile -----------------------------------------------------------------------
    def _read_profile(self) -> None:
        self.check_halt()
        open_ = False
        while not open_:
            if self.tapper.left("profile_icon") <= 0 or not self.press(
                "profile_icon", profile_icon
            ):
                raise self.lost(self.device.screenshot(), "the profile did not open")
            _, open_ = self.wait(lambda shot: profile_x(shot) is not None, OPEN_S)
        self.profile.append(self._still())
        while self.tapper.left(SWIPE) > 0:
            if self.aim(profile_x) is None:
                raise self.lost(self.device.screenshot(), "the profile is not shown any more")
            self.plan_tapper.swipe_profile()
            before = scrolled(self.profile[-1])
            frame = self._still()
            if scrolled(frame) == before:
                break
            self.profile.append(frame)
            read = read_profile(self.profile)
            if read is not None and len(read.units) == len(profile_layout.SECTION_OF):
                break
        self._close_profile()

    def _still(self) -> Frame:
        """The profile once it does not scroll any more."""
        last: list[int | None] = [None]

        def steady(shot: Frame) -> bool:
            shift = None if profile_x(shot) is None else scrolled(shot)
            same = shift is not None and shift == last[0]
            last[0] = shift
            return same

        frame, still = self.wait(steady, OPEN_S)
        if not still:
            raise self.lost(frame, "the profile cannot be read")
        return frame

    def _close_profile(self) -> None:
        for _ in range(2):
            if not self.press("profile_x", profile_x):
                break
            _, closed = self.wait(lambda shot: scout_view(shot) is not None, OPEN_S)
            if closed:
                return
        raise self.lost(self.device.screenshot(), "the profile did not close")

    # -- home --------------------------------------------------------------------------------
    def _way_home(self) -> str:
        """First out of the profile and the scout view, then as every visit."""
        for _ in range(OUT_STEPS):
            frame = self.device.screenshot()
            if profile_x(frame) is not None:
                kind, find = "profile_x", profile_x
            elif war_map(frame) is not None:
                kind, find = "war_map", war_map
            elif self._loading():
                continue
            else:
                break
            if self.tapper.left(kind) <= 0:
                return f"{kind}: the way out does not work"
            if self.press(kind, find):
                self.wait(lambda shot, find=find: find(shot) is None, LEAVE_S)
        return super()._way_home()

    def _loading(self) -> bool:
        """After "Scout" the view may still come. True once it is there."""
        sent = self.tapper.sent
        if not sent or sent[-1] not in ("own_scout", "enemy_scout", "early_scout"):
            return False
        frame, shown = self.wait(
            lambda shot: war_map(shot) is not None or war_look(shot) is not None, SCOUT_S
        )
        return shown and war_map(frame) is not None


def make_plan_hand(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    *,
    member: int | None,
    enemy: int | None,
    dry_run: bool,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    halt: Callable[[], bool] = lambda: False,
) -> PlanHand:
    hand = make_war_hand(
        config, classifier, device, dry_run=dry_run, save=save, sleep=sleep, clock=clock,
        kind=PlanHand, member=member, enemy=enemy, halt=halt,
    )  # fmt: skip
    hand.tapper = PlanTapper(hand.device, sleep)
    return hand
