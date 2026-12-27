"""A 16:9 picture of the game as the frame of 1200x750 the bot reads, and points back.

``View.frame`` draws the frame in one step straight from the captured picture: the base of the
layout and over it the parts from the edges (``wide_layouts``). ``View.target`` sends a point
back through the part that shows it, so what is seen is what is tapped. A ``MapPoint`` was
worked out and not seen: it always goes back through the base. Either is refused, never moved,
when a button or display of the wide picture lies at that place.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.dimming import COUNTER_AREA
from cocbot.geometry import Frame, MapPoint, Point, Region, Size
from cocbot.wide_layouts import FRAME, Layout, Part
from cocbot.wide_pick import pick, warp

# The counters of a village or battle, at their own edge whatever is shown.
STRIP = Part(COUNTER_AREA, "R", dx=0.45)
# An older look than this says nothing about a tap: the device looks once more before it.
FRESH_S = 3.0


@dataclass(frozen=True)
class _Way:
    """How a part lies in a wide picture: x is at ``kx`` * x + ``tx``."""

    box: Region
    kx: float
    tx: float
    ky: float
    ty: float

    def at(self, point: Point) -> tuple[float, float]:
        return self.kx * (point.x + 0.5) + self.tx, self.ky * (point.y + 0.5) + self.ty

    def shows(self, point: Point) -> bool:
        box = self.box
        return box.x <= point.x < box.x + box.w and box.y <= point.y < box.y + box.h

    def covers(self, x: float, y: float) -> bool:
        box = self.box
        return (
            box.x <= (x - self.tx) / self.kx < box.x + box.w
            and box.y <= (y - self.ty) / self.ky < box.y + box.h
        )


def _way(part: Part, wide: float) -> _Way:
    return _Way(part.box, *part.x(wide), *part.y(wide))


@dataclass(frozen=True)
class _Ways:
    base: _Way
    parts: tuple[_Way, ...]
    # Places of the frame where the base shows what belongs to an edge.
    black: tuple[Region, ...]
    keep_out: tuple[_Way, ...]


@cache
def _ways(layout: Layout, wide: float) -> _Ways:
    base = _way(layout.base, wide)
    parts = tuple(_way(part, wide) for part in layout.parts)
    edges = tuple(part for part in layout.parts if not part.again)
    keep_out = tuple(_way(part, wide) for part in edges + layout.keep_out)
    black = []
    for way in keep_out if layout.has_map and base.kx != 1 else ():
        box = way.box
        xs = [
            min(max(round((way.kx * x + way.tx - base.tx) / base.kx), 0), FRAME.width)
            for x in (box.x, box.x + box.w)
        ]
        ys = [
            min(max(round((way.ky * y + way.ty - base.ty) / base.ky), 0), FRAME.height)
            for y in (box.y, box.y + box.h)
        ]
        black.append(Region(xs[0], ys[0], xs[1] - xs[0], ys[1] - ys[0]))
    return _Ways(base, parts, tuple(black), keep_out)


@dataclass(frozen=True)
class View:
    """The layout of one picture of the size ``surface``."""

    layout: Layout
    surface: Size

    @property
    def wide(self) -> float:
        """The width of the picture when it is 750 high."""
        return self.surface.width * FRAME.height / self.surface.height

    def frame(self, picture: Frame) -> Frame:
        ways = _ways(self.layout, self.wide)
        frame = warp(picture, self.layout.base)
        for region in ways.black:
            region.crop(frame)[:] = 0
        for part in self.layout.parts:
            part.box.crop(frame)[:] = warp(picture, part)
        sharpen = self.layout.sharpen
        if sharpen is not None:
            by = sharpen.small if self.surface.height < FRAME.height else sharpen.by
            there = sharpen.box.crop(frame)
            if by:
                soft = cv2.GaussianBlur(there, (0, 0), 1.0)
                there[:] = cv2.addWeighted(there, 1 + by, soft, -by, 0)
        return frame

    def target(self, point: Point) -> Point | None:
        """Where ``point`` of the frame lies in the picture; None: nothing may be tapped."""
        ways = _ways(self.layout, self.wide)
        shown = None
        if not isinstance(point, MapPoint):
            shown = next((way for way in reversed(ways.parts) if way.shows(point)), None)
        x, y = (shown or ways.base).at(point)
        if shown is None and any(way.covers(x, y) for way in ways.keep_out):
            return None
        return self._pixel(x, y)

    def _pixel(self, x: float, y: float) -> Point | None:
        unit = self.surface.height / FRAME.height
        raw = Point(round(x * unit - 0.5), round(y * unit - 0.5))
        inside = 0 <= raw.x < self.surface.width and 0 <= raw.y < self.surface.height
        return raw if inside else None

    def drag(self, start: Point, end: Point) -> tuple[Point, Point] | None:
        """The ends of a drag. The whole of it follows the part that shows its start, so it is
        as long and as straight as it was asked for; it ends inside the picture."""
        first = self.target(start)
        if first is None:
            return None
        ways = _ways(self.layout, self.wide)
        shown = None
        if not isinstance(start, MapPoint):
            shown = next((way for way in reversed(ways.parts) if way.shows(start)), None)
        x, y = (shown or ways.base).at(end)
        unit = self.surface.height / FRAME.height
        last = Point(
            int(np.clip(round(x * unit - 0.5), 0, self.surface.width - 1)),
            int(np.clip(round(y * unit - 0.5), 0, self.surface.height - 1)),
        )
        return first, last


# Any 16:9 picture: they differ by less than a pixel.
_NOMINAL = Size(1600, 900)


def hidden(layout: Layout, point: Point) -> bool:
    """Whether the map point ``point`` lies under a button or display now: only at 16:9, where
    the map is drawn larger and the buttons are not. The device would send nothing there; who
    chooses points asks this first."""
    if not scaled.wide():
        return False
    return View(layout, _NOMINAL).target(MapPoint.of(point)) is None


def seams(layout: Layout) -> tuple[Region, ...]:
    """The places of a frame drawn by ``layout`` that do not show its base: what is left black
    and the parts from the edges. Their borders are drawn by the bot, not by the game."""
    ways = _ways(layout, View(layout, _NOMINAL).wide)
    return *ways.black, *(part.box for part in layout.parts)


class WideEye:
    """What one device remembers of its last look: the table a tap goes back through."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.view: View | None = None
        self._at = 0.0

    def look(self, picture: Frame) -> tuple[Frame, Frame]:
        """(the frame, the strip with the resource counters)"""
        self.view = View(pick(picture), Size(picture.shape[1], picture.shape[0]))
        self._at = self._clock()
        return self.view.frame(picture), warp(picture, STRIP, cv2.INTER_CUBIC)

    @property
    def asks_strip(self) -> bool:
        """The last frame does not show the counters."""
        return self.view is not None and self.view.layout.ask_strip

    @property
    def may_hide_village(self) -> bool:
        """The last frame may be a window over the village, whose corners it does not show."""
        return self.view is not None and not self.view.layout.has_map

    def forget(self) -> None:
        """The game is not drawn for 16:9 now: an older look says nothing any more."""
        self.view = None

    def steady(self, picture: Callable[[], Frame], surface: Size) -> View | None:
        """The view a tap may use: that of the last frame. When that is a while ago, or the
        picture has another size than ``surface`` by now, the game is looked at once more;
        None when it shows another kind of screen now."""
        last = self.view
        if last is not None and last.surface == surface and self._clock() - self._at <= FRESH_S:
            return last
        now = picture()
        view = View(pick(now), Size(now.shape[1], now.shape[0]))
        if last is not None and view.layout != last.layout:
            return None
        self.view, self._at = view, self._clock()
        return view
