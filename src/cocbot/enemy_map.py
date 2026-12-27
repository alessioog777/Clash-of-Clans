"""Where the 44 by 44 tiles of an enemy village lie on a frame, measured on every frame.

The view of a battle, zoomed out as far as it goes, is not the same in every village: over
18 villages the scale differed by 0.97 to 1.05 and the middle of the map by up to 47 px, so
the one diamond of ``battle_layout`` is off by 1.4 tiles on average (4.6 at worst). What
is the same is the scenery around the field. ``measure_enemy_map`` finds it again (ORB
points of the frame against the stored points of a scenery whose map is known) and takes
scale and shift from it.

An unknown scenery, a zoomed-in view or a covered frame gives None, never a guess. Known
today are the ``SCENERIES`` (assets/enemy/scenery_*.npz, points and descriptors, no
picture); ``war`` is that of the ten bases of a clan war of 24.12.2026. Reads a frame, sends
nothing.

Tiles are those of the bot's diamond: (0, 0) is the top corner of the field, (44, 0) the
right one, (0, 44) the left one and (44, 44) the bottom one.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from zipfile import BadZipFile

import cv2
import numpy as np
import numpy.typing as npt

from cocbot import scaled
from cocbot.battle_layout import HUD_AREAS
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.wide_layouts import BATTLE
from cocbot.wide_view import seams

ENEMY_DIR = Path(__file__).parent / "assets" / "enemy"
SCENERY_FILE = ENEMY_DIR / "scenery_default.npz"
# In the order they are tried: nearly every village has the first one. The names of the
# others are our own words for what they show. No farm village has the last one: tried after
# all others it costs time only where nothing fits (below 0.1 s).
WAR_SCENERY = "war"
SCENERIES = ("default", "pixel", "haunted", "workshop", "winter_night", WAR_SCENERY)
FRAME_SIZE = Size(1200, 750)
# What reading a missing, cut or foreign asset file raises.
ASSET_ERRORS = (OSError, KeyError, ValueError, EOFError, BadZipFile)
TILES = 44
# Pixels from the middle line per tile step at scale 1.
TILE_X = 435 / TILES
TILE_Y = 326 / TILES
# The upright picture every frame is brought to: scale 1, the top corner always here.
CANONICAL_SIZE = Size(900, 720)
CANONICAL_TOP = Point(450, 40)

# The field with its border: its buildings and walls differ in every village.
_FIELD = ((135, 355), (600, 5), (1065, 355), (600, 705))
# Names, buttons, timers and cards: what is drawn there does not move with the map.
_COVERED = (
    Region(0, 0, 270, 170),
    Region(940, 0, 260, 140),
    Region(480, 0, 240, 75),
    Region(0, 540, 560, 90),
    Region(1000, 510, 200, 120),
    Region(0, 618, 1200, 132),
)
_FEATURES = 4000
_FAST_THRESHOLD = 10
_RATIO = 0.75
_RANSAC_PX = 2.0
# The search for the move ends when it is this sure to have tried a sample without a wrong
# pair. At 0.99 that is after about seven samples, and how many points agree is luck.
_SURE = 0.99
_WIDE_SURE = 1 - 1e-7
# At 16:9 the frame is put together (``wide_view``): points this near to a border see it.
_SEAM_PX = 12
# Measured: the known scenery had 895 to 1526 inliers (share 0.76 or more), others 2 to 6;
# a village of 23.12. in snowfall only 275 to 301, and its map was right.
MIN_INLIERS = 100
MIN_INLIER_SHARE = 0.6
# At 16:9 less of the scenery is on the frame, and it is drawn softer: a real village had 120
# to 170 (share 0.67 or more). On 184 real pictures and 103 villages drawn as at 16:9 a wrong
# scenery had 8 at most, and 4 at most with a turn, scale and middle that are allowed.
WIDE_MIN_INLIERS = 50
MAX_TURN_DEG = 0.1
SCALE_RANGE = (0.93, 1.10)
MIDDLE = Point(600, 355)
MAX_MIDDLE_PX = 80.0
# Obstacles and decorations stand up to three tiles outside the field, and are drawn higher.
_RIM_TILES = 4


@dataclass(frozen=True)
class EnemyMap:
    """Scale and place of the field on one frame."""

    scale: float
    top_x: float  # the top corner, tile (0, 0), in pixels of the frame
    top_y: float
    inliers: int = 0  # scenery points that agree on it
    scenery: str = ""

    def to_pixel(self, tx: float, ty: float) -> tuple[float, float]:
        return (
            self.top_x + (tx - ty) * TILE_X * self.scale,
            self.top_y + (tx + ty) * TILE_Y * self.scale,
        )

    def to_tile(self, x: float, y: float) -> tuple[float, float]:
        across = (x - self.top_x) / (TILE_X * self.scale)
        down = (y - self.top_y) / (TILE_Y * self.scale)
        return (down + across) / 2, (down - across) / 2

    def canonical(self, frame: Frame) -> Frame:
        """The field of ``frame`` at scale 1 with its top corner at ``CANONICAL_TOP``."""
        s = self.scale
        back = np.array(
            [
                [s, 0, self.top_x - CANONICAL_TOP.x * s],
                [0, s, self.top_y - CANONICAL_TOP.y * s],
            ],
            np.float32,
        )
        return cv2.warpAffine(
            frame,
            back,
            (CANONICAL_SIZE.width, CANONICAL_SIZE.height),
            flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_CONSTANT,
        )

    def visible_share(self) -> float:
        """The share of the tiles no button, name or card covers: nothing is known of the
        others (the troop bar hides the bottom corner), so no building found there does not
        mean that there is none."""
        covered = HUD_AREAS[FRAME_SIZE]
        seen = 0
        for tx in range(TILES):
            for ty in range(TILES):
                x, y = self.to_pixel(tx + 0.5, ty + 0.5)
                seen += (0 <= x < FRAME_SIZE.width and 0 <= y < FRAME_SIZE.height) and not any(
                    r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in covered
                )
        return seen / TILES**2


@dataclass(frozen=True)
class Scenery:
    """The points of one scenery and the map of the frame they were taken from."""

    name: str
    map: EnemyMap
    points: npt.NDArray[np.float32]  # (n, 2)
    descriptors: npt.NDArray[np.uint8]  # (n, 32)


@cache
def _mask(wide: bool) -> npt.NDArray[np.uint8]:
    mask = np.full((FRAME_SIZE.height, FRAME_SIZE.width), 255, np.uint8)
    cv2.fillConvexPoly(mask, np.array(_FIELD, np.int32), 0)
    for region in _COVERED:
        region.crop(mask)[:] = 0
    for r in seams(BATTLE) if wide else ():
        left, top = max(0, r.x - _SEAM_PX), max(0, r.y - _SEAM_PX)
        mask[top : r.y + r.h + _SEAM_PX, left : r.x + r.w + _SEAM_PX] = 0
    return mask


def scenery_points(
    frame: Frame, without: EnemyMap | None = None
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.uint8]] | None:
    """The ORB points and descriptors of ``frame`` outside the field and the displays, and
    outside the rim of the map ``without``: trees and decorations of one village stand there."""
    mask = _mask(scaled.wide())
    if without is not None:
        low, high = -_RIM_TILES, TILES + _RIM_TILES
        corners = ((low, low), (high, low), (high, high), (low, high))
        rim = np.array([without.to_pixel(*corner) for corner in corners])
        mask = cv2.fillConvexPoly(mask.copy(), np.rint(rim).astype(np.int32), 0)
    orb = cv2.ORB_create(_FEATURES, fastThreshold=_FAST_THRESHOLD)
    found, descriptors = orb.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), mask)
    if descriptors is None:
        return None
    return np.array([p.pt for p in found], np.float32).reshape(-1, 2), descriptors


def load_scenery(path: Path = SCENERY_FILE) -> Scenery:
    """A stored scenery (written by ``scripts/build_enemy_templates.py``)."""
    try:
        with np.load(path, allow_pickle=False) as data:
            points, descriptors = data["points"], data["descriptors"]
            scale, top_x, top_y = (float(v) for v in data["map"])
    except ASSET_ERRORS as exc:
        raise VisionError(f"cannot read the scenery {path}: {exc}") from exc
    if (
        points.ndim != 2
        or points.shape[1] != 2
        or descriptors.dtype != np.uint8
        or descriptors.shape != (len(points), 32)
        or not all(math.isfinite(v) for v in (scale, top_x, top_y))
    ):
        raise VisionError(f"{path} is no scenery file")
    name = path.stem.removeprefix("scenery_")
    known = EnemyMap(scale, top_x, top_y, len(points), name)
    return Scenery(name, known, points.astype(np.float32), descriptors)


def load_sceneries() -> list[Scenery]:
    """All known sceneries, the usual one first."""
    return [load_scenery(ENEMY_DIR / f"scenery_{name}.npz") for name in SCENERIES]


def measure_enemy_map(frame: Frame, sceneries: Sequence[Scenery]) -> EnemyMap | None:
    """The map of a zoomed-out enemy village, or None when no scenery fits clearly. The
    first that fits is taken: a wrong one never came near ``MIN_INLIERS``."""
    if frame.shape != (FRAME_SIZE.height, FRAME_SIZE.width, 3) or frame.dtype != np.uint8:
        return None
    seen = scenery_points(frame)
    if seen is None:
        return None
    fits = (_fit(scenery, *seen) for scenery in sceneries)
    return next((fit for fit in fits if fit is not None), None)


def _fit(
    scenery: Scenery, points: npt.NDArray[np.float32], descriptors: npt.NDArray[np.uint8]
) -> EnemyMap | None:
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(scenery.descriptors, descriptors, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < _RATIO * p[1].distance]
    least = WIDE_MIN_INLIERS if scaled.wide() else MIN_INLIERS
    if len(good) < least:
        return None
    move, inlier = cv2.estimateAffinePartial2D(
        scenery.points[[m.queryIdx for m in good]],
        points[[m.trainIdx for m in good]],
        ransacReprojThreshold=_RANSAC_PX,
        confidence=_WIDE_SURE if scaled.wide() else _SURE,
    )
    if move is None:
        return None
    inliers = int(inlier.sum())
    grown = math.hypot(move[0, 0], move[1, 0])
    turn = math.degrees(math.atan2(move[1, 0], move[0, 0]))
    known = scenery.map
    top_x, top_y = (float(v) for v in move @ np.array([known.top_x, known.top_y, 1.0]))
    fit = EnemyMap(grown * known.scale, top_x, top_y, inliers, scenery.name)
    x, y = fit.to_pixel(TILES / 2, TILES / 2)
    if (
        inliers < least
        or inliers < MIN_INLIER_SHARE * len(good)
        or abs(turn) > MAX_TURN_DEG
        or not SCALE_RANGE[0] <= fit.scale <= SCALE_RANGE[1]
        or math.hypot(x - MIDDLE.x, y - MIDDLE.y) > MAX_MIDDLE_PX
    ):
        return None
    return fit
