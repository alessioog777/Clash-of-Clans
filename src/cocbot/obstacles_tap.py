"""The only path from the obstacle routine to ``device.tap``: ``ObstacleTapper``.

Three kinds of tap, each with its own rule for the point and its own budget per call:

* ``obstacle``: a point of the village map (``map_point_problem``: inside the collect safe
  region or in ``TOP_STRIP`` above it, off every HUD part). The place of a
  selection's bar and banner is allowed: the routine has just seen, twice, that nothing is
  selected;
* ``remove``: inside the bar row, inside the body of the "Remove" button just read, at
  least ``BLUE_GAP`` pixels off every blue body ("Move" spends a Shovel), off the
  forbidden areas; at most one per selected obstacle;
* ``deselect``: open grass, under the same rule and off the bar and banner, which are open.

A refusal raises ``ObstacleError``: it is a mistake of the routine, never a state of the
game. Zooming out goes through ``upgrade_zoom.ZoomOut`` and its own tapper.
"""

import logging
from collections.abc import Callable, Sequence

from cocbot.collect import CollectLayout
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, UpgradeError
from cocbot.geometry import MapPoint, Point, Region
from cocbot.handlers import TapLimiter
from cocbot.obstacles_bar import BODY, TAP, ObstacleBar
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import BAR_ROW, TOP_STRIP, check_point, map_point_problem

log = logging.getLogger("cocbot.obstacles")

# Taps on obstacles beyond the limit of the call: those that turned out to be others.
SPARE_OBSTACLES = 3
SPARE_DESELECTS = 1
# Two taps of one kind are at least this far apart, in seconds.
KEY_INTERVAL_S = 2.0
BLUE_GAP = 30


class ObstacleError(BotError):
    """The obstacle routine refused a tap: outside its rule or over its budget."""

    exit_code = 3


class DryStop(Exception):
    """A dry-run device logged the first tap: nothing after it could be checked."""


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def obstacle_point_problem(point: Point, safe: Region, exclusions: Sequence[Region]) -> str:
    """Why an obstacle recognised at ``point`` must not be tapped ("" when it may), with
    nothing selected."""
    if _inside(point, TOP_STRIP) and not any(_inside(point, box) for box in exclusions):
        safe = TOP_STRIP
    return map_point_problem(point, safe, exclusions, nothing_selected=True)


def remove_problem(bar: ObstacleBar) -> str:
    """Why the point of ``bar`` must not be tapped as its "Remove" ("" when it may)."""
    if bar.tap is None or bar.removes != 1 or not bar.body:
        return "no single beige Remove button"
    point = bar.tap
    body = Region(point.x - TAP.x + BODY.x, point.y - TAP.y + BODY.y, BODY.w, BODY.h)
    if not _inside(point, BAR_ROW) or not _inside(point, body):
        return f"({point.x}, {point.y}) is outside the button"
    for blue in bar.blue:
        if blue.x - BLUE_GAP < point.x < blue.x + blue.w + BLUE_GAP:
            return f"({point.x}, {point.y}) is too close to a blue button"
    try:
        check_point("remove", point)
    except UpgradeError as exc:
        return str(exc)
    return ""


class ObstacleTapper:
    """One instance per call; ``taps`` is every tap it sent, in order."""

    def __init__(
        self,
        device: Device,
        collect: CollectLayout,
        limit: int,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        after_tap_s: float,
    ) -> None:
        self._device = device
        self._collect = collect
        self._sleep = sleep
        self._clock = clock
        self._after_tap_s = after_tap_s
        self._limiter = TapLimiter(KEY_INTERVAL_S)
        self._last: dict[str, float] = {}
        self._budgets = {
            "obstacle": limit + SPARE_OBSTACLES,
            "remove": limit,
            "deselect": limit + SPARE_OBSTACLES + SPARE_DESELECTS,
        }
        # True from an obstacle tap to its "Remove": one of these per selection.
        self._may_remove = False
        self.taps: list[str] = []

    def left(self, kind: str) -> int:
        return self._budgets[kind] - self.taps.count(kind)

    def map_problem(self, point: Point, kind: str = "obstacle") -> str:
        safe, exclusions = self._collect.safe_region, self._collect.exclusions
        if kind == "obstacle":
            return obstacle_point_problem(point, safe, exclusions)
        return map_point_problem(point, safe, exclusions)

    def pause(self, kind: str) -> None:
        """Wait until a tap of ``kind`` may be sent again (before the look it relies on)."""
        last = self._last.get(kind)
        if last is not None:
            wait = KEY_INTERVAL_S - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)

    def obstacle(self, kind: str, point: Point) -> None:
        self._map_tap("obstacle", kind, point)
        self._may_remove = True

    def deselect(self, point: Point) -> None:
        self._map_tap("deselect", "grass", point)
        self._may_remove = False

    def _map_tap(self, kind: str, target: str, point: Point) -> None:
        problem = self.map_problem(point, kind)
        if problem:
            raise ObstacleError(f"{kind}: {problem}")
        self._send(kind, target, point)

    def remove(self, bar: ObstacleBar) -> None:
        problem = remove_problem(bar)
        if problem or bar.tap is None:
            raise ObstacleError(f"remove: {problem}")
        if not self._may_remove:
            raise ObstacleError("remove: it was tapped already for this obstacle: never twice")
        self._may_remove = False
        self._send("remove", bar.title, bar.tap)

    def _send(self, kind: str, target: str, point: Point) -> None:
        if self.left(kind) <= 0:
            raise ObstacleError(f"{kind}: its budget of {self._budgets[kind]} tap(s) is used up")
        now = self._clock()
        if not self._limiter.allow(kind, now):
            raise ObstacleError(f"{kind}: less than {KEY_INTERVAL_S:g} s after the last one")
        self._last[kind] = now
        self.taps.append(kind)
        log.info(format_event("obstacles_tap", kind=kind, target=target, x=point.x, y=point.y))
        self._device.tap(point if kind == "remove" else MapPoint.of(point))
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(self._after_tap_s)

    def zoomed(self, turns: Sequence[object]) -> None:
        """Note the wheel turns of the zoom-out among the inputs of the call."""
        self.taps.extend("zoom" for _ in turns)
