"""Basic geometry types. All coordinates are device pixels of the configured frame."""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from cocbot.errors import InputError

# BGR image, shape (height, width, 3).
Frame = npt.NDArray[np.uint8]


@dataclass(frozen=True)
class Size:
    width: int
    height: int

    def __str__(self) -> str:
        return f"{self.width}x{self.height}"


@dataclass(frozen=True)
class Point:
    x: int
    y: int


class MapPoint(Point):
    """A point of the map that was worked out, not seen: on a screen of another shape a button
    may be shown there, and the point must not be taken for it (``wide_view``). Everywhere
    else it is the plain point."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Point) and (self.x, self.y) == (other.x, other.y)

    def __hash__(self) -> int:
        return hash((self.x, self.y))

    @classmethod
    def of(cls, point: Point) -> "MapPoint":
        return cls(point.x, point.y)


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    w: int
    h: int

    def center(self) -> Point:
        return Point(self.x + self.w // 2, self.y + self.h // 2)

    def crop(self, frame: Frame) -> Frame:
        """Return the part of ``frame`` covered by this region (a view, not a copy)."""
        return frame[self.y : self.y + self.h, self.x : self.x + self.w]

    def require_inside(self, size: Size) -> None:
        """Raise ``ValueError`` unless the region is non-empty and lies fully inside ``size``."""
        if self.w <= 0 or self.h <= 0:
            raise ValueError(f"region {self} must have a positive width and height")
        if self.x < 0 or self.y < 0:
            raise ValueError(f"region {self} must not start at a negative coordinate")
        if self.x + self.w > size.width or self.y + self.h > size.height:
            raise ValueError(f"region {self} is outside the {size} frame")


def require_point(p: Point, size: Size) -> Point:
    """Return ``p`` if it is a valid pixel of a screen of ``size``, else raise ``InputError``."""
    if type(p.x) is not int or type(p.y) is not int:
        raise InputError(f"coordinates must be integers, got ({p.x!r}, {p.y!r})")
    if not (0 <= p.x < size.width and 0 <= p.y < size.height):
        raise InputError(f"point ({p.x}, {p.y}) is outside the {size} screen")
    return p
