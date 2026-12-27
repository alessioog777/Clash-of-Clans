"""How a game picture of another size is brought to the reference size, and points back.

Google Play Games draws the game in 5 % steps of the maximized window, so whether the
reference size (1200x750) is one of them depends on the screen of the PC: 1920x1200 at
150 % has it, 1680x1050 does not. The window is then given a larger step (``BEST``), every
frame is scaled down to the reference size and every point is scaled up on its way to the
window. The picture lies at the top left of the client area; the rest of it is black.

The shape of the picture is the one the screen had when the game was started. A picture of
16:9 is read too: the buttons stick to the edges, and ``wide_view`` puts them where the bot
looks for them. Any other shape is refused, and 16:9 as well when the user has asked for the
16:10 shape (``--fix-screen``).
"""

from collections.abc import Iterator
from dataclasses import dataclass

import cv2

from cocbot.geometry import Frame, Point, Size

# Width by height may differ by so much: both are whole pixels (1233x770 is 1.6013).
ASPECT_SLACK = 0.01
WIDE = Size(1600, 900)
# ``wide_view`` draws frames of this size only.
WIDE_READS = Size(1200, 750)
# The client widths that are tried, as parts of the reference width: a step is 5 % of the
# maximized window, which is less than 9 % of the reference width up to a 4K screen.
# With a larger picture than this the numbers are no longer known to be read (25.12.).
MAX_SCALE = 1.4
# At this scale the most is read (1446x904 on 25.12.: everything; at 1.08, 1.14 and 1.27 nearly
# everything, at 0.95 and 1.02 the open builder menu is not recognised). The picture may be up
# to a step smaller than the client area, so the first one asked for is a little larger.
BEST = 1.205
FIRST = 1.24
_GROW = tuple(sorted((1 + 0.02 * n for n in range(1, 16)), key=lambda part: abs(part - FIRST)))
_SHRINK = tuple(1 - 0.03 * n for n in range(1, 8))


def same_shape(surface: Size, size: Size) -> bool:
    if surface.width <= 0 or surface.height <= 0:
        return False
    return abs(surface.width / surface.height - size.width / size.height) <= ASPECT_SLACK


def is_wide(surface: Size) -> bool:
    return same_shape(surface, WIDE)


def readable(surface: Size, size: Size) -> bool:
    """Whether the bot can play on a picture of this shape."""
    return same_shape(surface, size) or (is_wide(surface) and size == WIDE_READS)


def clients_to_try(size: Size, *, wide: bool = False) -> Iterator[Size]:
    """Client sizes, the best first; the smaller ones than the reference size last.

    Each is one row higher than the picture needs: that marks a window whose size this search
    has chosen. The next command leaves it alone, also on a screen so small that the picture
    is hardly larger than the reference size; a size that an older version chose (without the
    row, and the smallest picture instead of the best one) is looked for anew, once.

    ``wide``: for a 16:9 picture that is as high, so as sharp, as the usual one."""
    width = size.height * WIDE.width / WIDE.height if wide else size.width
    for part in (*_GROW, *_SHRINK):
        yield Size(round(width * part), round(size.height * part) + 1)


def scale_of(surface: Size, size: Size) -> float:
    """How much larger than the reference size things are drawn in ``surface``."""
    if is_wide(surface):
        return surface.height / size.height
    return surface.width / size.width


def usable(client: Size, surface: Size, size: Size) -> bool:
    """Whether the window can stay as it is."""
    inside = surface.width <= client.width and surface.height <= client.height
    return inside and 1 <= scale_of(surface, size) <= MAX_SCALE and readable(surface, size)


def shape_name(surface: Size) -> str:
    """ "16:9" and the like, for messages."""
    for wide, high in ((16, 9), (16, 10), (3, 2), (4, 3), (21, 9), (32, 9)):
        if same_shape(surface, Size(wide * 100, high * 100)):
            return f"{wide}:{high}"
    return str(surface)


@dataclass(frozen=True)
class Fit:
    """``surface``: the size of the game picture in a client area of ``client``."""

    size: Size
    client: Size
    surface: Size

    @property
    def exact(self) -> bool:
        return self.surface == self.size

    @property
    def wide(self) -> bool:
        """The picture is one of 16:9: ``wide_view`` draws the frame, not this class."""
        return not same_shape(self.surface, self.size) and readable(self.surface, self.size)

    def picture(self, client: Frame) -> Frame:
        """The game in a picture of the whole client area, as large as it was captured."""
        return client[: self.surface.height, : self.surface.width]

    def frame(self, picture: Frame) -> Frame:
        """The client area ``picture`` as a frame of the reference size."""
        if self.exact and self.client == self.size:
            return picture
        game = picture[: self.surface.height, : self.surface.width]
        if self.exact:
            return game  # the client area may still be larger than the picture
        # The sharpest way: with INTER_AREA the gold of 25.12. was not read at 4 of 5 sizes.
        return cv2.resize(game, (self.size.width, self.size.height), interpolation=cv2.INTER_CUBIC)

    def point(self, point: Point) -> Point:
        """Where ``point`` of the reference size lies in the client area."""
        if self.exact:
            return point

        def scaled(value: int, real: int, wanted: int) -> int:
            return min(max(round((value + 0.5) * real / wanted - 0.5), 0), real - 1)

        return Point(
            scaled(point.x, self.surface.width, self.size.width),
            scaled(point.y, self.surface.height, self.size.height),
        )
