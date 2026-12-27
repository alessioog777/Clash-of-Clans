"""Where the village stands on screen: the reference view of ``config/upgrade.toml``
found in a frame by its two view probes, at a scale and an offset.

Measured on ``captures/20261217-01*``: zoomed out as far as the wheel at ``ZOOM_POINT``
goes, the village stood at scale 1.0 (the reference) or 1.045 (after a reload: how far the
wheel zooms out depends on where the camera stands); the default views after loading at
1.025 and 1.05, one notch in from the reference at 1.10. After the automatic game
restart of 21.12. the camera stood 78 pixels lower at scale 1.01 (captures/en/more/
20261221-104639-981): the left probe then reaches under the HUD's event arrow, whose
pixels (``HUD_COVER``) are left out of the match. A pure frame test: no state, no input.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_layout import FORBIDDEN, FRAME, ZOOM_POINT, ViewProbe

# The scales of a view the routine works on, relative to the reference view: zoomed out
# as far as the wheel goes, which depends on where the camera stands (measured 1.0 and
# 1.045; the default view after loading: 1.025 and 1.05; one notch in from 1.0: 1.10).
VIEW_SCALES = (0.97, 1.08)
# On a 16:9 screen the lowest zoom shows the map larger (27.12.: 1.10 and 1.135).
WIDE_VIEW_SCALES = (0.97, 1.19)
VIEW_SCALE_STEP = 0.005
# How far the camera may stand from the reference view, in pixels (after the game restart
# of 21.12.: 78 pixels down).
VIEW_PAN = 100
# The HUD over the map, never part of a probe's match: the buttons of ``FORBIDDEN``, the
# event arrow as far as it bounces (seen from y 570 to 670), the shield and the row of
# calendar, news and arrow beside it. A probe keeps at least ``PROBE_MIN_VISIBLE`` of its
# pixels outside them, or it is not found.
HUD_COVER: tuple[Region, ...] = (
    *FORBIDDEN.values(),
    Region(145, 560, 100, 115),
    Region(140, 665, 300, 85),
)
PROBE_MIN_VISIBLE = 0.6
# Both probes at least this good (real views: 0.85 and more after scaling, 0.93 and more
# at scale 1.0; zoomed-in views below 0.3) and their offsets this close (in pixels; at
# 2.5 % from the true scale they are 19 apart).
VIEW_MIN_SCORE = 0.8
VIEW_MAX_SPREAD = 3.0
VIEW_MAX_DIFF = 40.0
# Two looks show one view when they map a point within this many pixels of each other.
# Neighbouring scale steps fit one frame almost equally well (after a reload 1.045 and
# 1.050 scored 0.863 and 0.843) and map a point at most 1 pixel apart.
VIEW_SAME_PX = 2
# The coarse pass: the frame at half size, the scales it keeps (offsets of both probes
# within 8 pixels, the weaker probe at 0.6 or more: real views 0.8 and more there) and the
# pixels around a candidate's offsets the full-size pass searches.
COARSE = 0.5
COARSE_MIN_SCORE = 0.6
COARSE_MAX_SPREAD = 8.0
REFINE_PX = 4


# Why ``view_fit`` found no view.
NO_VIEW = "the view is not the zoomed-out village"


@dataclass(frozen=True)
class ViewFit:
    """Where the reference view lies in a frame: a point ``p`` of it is at
    ``(p - ZOOM_POINT) * scale + ZOOM_POINT + (dx, dy)``."""

    ok: bool
    reason: str = ""
    scale: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    score: float = 0.0

    def map(self, point: Point) -> Point:
        return Point(
            round((point.x - ZOOM_POINT.x) * self.scale + ZOOM_POINT.x + self.dx),
            round((point.y - ZOOM_POINT.y) * self.scale + ZOOM_POINT.y + self.dy),
        )

    def same_view(self, other: "ViewFit", point: Point) -> bool:
        """Two looks at one view, as far as ``point`` (of the reference view) goes: both
        map it within ``VIEW_SAME_PX`` of each other, whichever scale step each chose."""
        if not (self.ok and other.ok):
            return False
        mine, theirs = self.map(point), other.map(point)
        return abs(mine.x - theirs.x) <= VIEW_SAME_PX and abs(mine.y - theirs.y) <= VIEW_SAME_PX


def _scales() -> list[float]:
    low, high = WIDE_VIEW_SCALES if scaled.wide() else VIEW_SCALES
    count = round((high - low) / VIEW_SCALE_STEP)
    return [round(low + i * VIEW_SCALE_STEP, 4) for i in range(count + 1)]


# The scaled copies of each probe image. The entry keeps the source image itself: an id
# alone could be reused by another image once the first one is gone.
_SCALED: dict[tuple[int, float, float], tuple[np.ndarray, np.ndarray]] = {}


def _scaled(probe: ViewProbe, scale: float, factor: float) -> np.ndarray:
    source = probe.template.image
    key = (id(source), scale, factor)
    entry = _SCALED.get(key)
    if entry is None or entry[0] is not source:
        height, width = source.shape[:2]
        size = (round(width * scale * factor), round(height * scale * factor))
        method = cv2.INTER_AREA if scale * factor < 1 else cv2.INTER_LINEAR
        entry = _SCALED[key] = (source, cv2.resize(source, size, interpolation=method))
    return entry[1]


Found = tuple[float, float, float]


def _visible(left: int, top: int, width: int, height: int, grow: int) -> np.ndarray | None:
    """The mask of a probe at (left, top) of the full frame: 255 off the HUD (each part of
    ``HUD_COVER`` grown by ``grow`` pixels), 0 on it; None when nothing is covered."""
    mask = np.full((height, width), 255, np.uint8)
    for region in HUD_COVER:
        x0, y0 = max(region.x - grow - left, 0), max(region.y - grow - top, 0)
        x1 = min(region.x + region.w + grow - left, width)
        y1 = min(region.y + region.h + grow - top, height)
        if x0 < x1 and y0 < y1:
            mask[y0:y1, x0:x1] = 0
    return None if mask.all() else mask


def _probe_at(
    frame: Frame, probe: ViewProbe, scale: float, factor: float, near: Found | None
) -> Found:
    """(score, dx, dy) of ``probe`` at ``scale`` in ``frame`` (a full frame shrunk by
    ``factor``): searched within ``VIEW_PAN`` or, with ``near``, ``REFINE_PX`` around the
    offset found before. Offsets are in pixels of the full frame."""
    image = _scaled(probe, scale, factor)
    height, width = image.shape[:2]
    x = ((probe.at.x - ZOOM_POINT.x) * scale + ZOOM_POINT.x) * factor
    y = ((probe.at.y - ZOOM_POINT.y) * scale + ZOOM_POINT.y) * factor
    if near is None:
        left, top, pan = int(x), int(y), int(VIEW_PAN * factor)
    else:
        left, top, pan = round(x + near[1] * factor), round(y + near[2] * factor), REFINE_PX
    x0, y0 = max(left - pan, 0), max(top - pan, 0)
    x1 = min(left + width + pan + 1, frame.shape[1])
    y1 = min(top + height + pan + 1, frame.shape[0])
    if x1 - x0 < width or y1 - y0 < height:
        return 0.0, 0.0, 0.0
    # Only the full-size pass, a few pixels around a known offset, leaves the HUD out:
    # the mask stands where the probe was seen, grown by the pixels it may still move.
    mask = _visible(left, top, width, height, pan) if factor == 1 and near is not None else None
    if mask is not None and float(mask.mean()) / 255 < PROBE_MIN_VISIBLE:
        return 0.0, 0.0, 0.0
    result = cv2.matchTemplate(frame[y0:y1, x0:x1], image, cv2.TM_CCOEFF_NORMED, mask=mask)
    _, score, _, loc = cv2.minMaxLoc(np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0))
    px, py = x0 + loc[0], y0 + loc[1]
    patch = frame[py : py + height, px : px + width]
    if factor == 1:
        diff = cv2.absdiff(patch, image).mean(axis=2)
        shown = diff if mask is None else diff[mask > 0]
        if scaled.allowed(float(shown.mean())) > VIEW_MAX_DIFF:
            return 0.0, 0.0, 0.0
    return float(score), (px - x) / factor, (py - y) / factor


def _agreement(found: Sequence[Found]) -> tuple[float, float]:
    """The weaker score and the largest difference of the offsets."""
    spread = max(
        max(f[1] for f in found) - min(f[1] for f in found),
        max(f[2] for f in found) - min(f[2] for f in found),
    )
    return min(f[0] for f in found), spread


def view_fit(frame: Frame, probes: Sequence[ViewProbe]) -> ViewFit:
    """Find the reference view in ``frame``: the scale (in ``VIEW_SCALES``) at which both
    probes are found with offsets that agree, the best such scale by its weaker probe.
    A pass over every scale on the frame at half size picks the candidates; only those
    are searched on the full frame, a few pixels around where the coarse pass saw them."""
    if frame.shape[:2] != (FRAME.height, FRAME.width):
        return ViewFit(False, "the frame has another size")
    small = cv2.resize(
        frame,
        (round(FRAME.width * COARSE), round(FRAME.height * COARSE)),
        interpolation=cv2.INTER_AREA,
    )
    candidates = []
    for scale in _scales():
        found = [_probe_at(small, probe, scale, COARSE, None) for probe in probes]
        score, spread = _agreement(found)
        if score >= COARSE_MIN_SCORE and spread <= COARSE_MAX_SPREAD:
            candidates.append((score, scale, found))
    best: ViewFit | None = None
    for _, scale, coarse in candidates:
        found = [
            _probe_at(frame, p, scale, 1.0, near) for p, near in zip(probes, coarse, strict=True)
        ]
        score, spread = _agreement(found)
        if score < VIEW_MIN_SCORE or spread > VIEW_MAX_SPREAD:
            continue
        if best is None or score > best.score:
            dx = sum(f[1] for f in found) / len(found)
            dy = sum(f[2] for f in found) / len(found)
            best = ViewFit(True, "", scale, dx, dy, score)
    if best is None:
        return ViewFit(False, NO_VIEW)
    return best


# A view found before (the wall tap's) still stands when each probe is found at its
# scale within KEPT_PX of its offset and scores at least KEPT_MIN_SCORE. Snow over the
# forest probe took the live wall bar of 19.12. to 0.76 (below VIEW_MIN_SCORE: no view
# found, the wall stayed selected); the view had not moved (both probes 1-2 px off).
KEPT_MIN_SCORE = 0.7
KEPT_PX = 3.0


def view_kept(frame: Frame, probes: Sequence[ViewProbe], fit: ViewFit) -> bool:
    """Whether ``frame`` still shows the view ``fit`` found (the camera did not move)."""
    if not fit.ok or frame.shape[:2] != (FRAME.height, FRAME.width):
        return False
    for probe in probes:
        score, dx, dy = _probe_at(frame, probe, fit.scale, 1.0, (fit.score, fit.dx, fit.dy))
        if score < KEPT_MIN_SCORE or abs(dx - fit.dx) > KEPT_PX or abs(dy - fit.dy) > KEPT_PX:
            return False
    return True


# Grass at the deselect point: s5x_15 has hue 38..41 (OpenCV, 0..180), saturation 156,
# channel deviation 20; buildings and the zoomed view are far off.
GRASS_HUE = (30, 50)
GRASS_MIN_SATURATION = 80
GRASS_MIN_VALUE = 80
GRASS_MAX_STD = 30.0
GRASS_MIN_SHARE = 0.95
GRASS_HALF = 20


@dataclass(frozen=True)
class GrassVerdict:
    ok: bool
    reason: str = ""
    score: float = 0.0


def is_grass(frame: Frame, point: Point) -> GrassVerdict:
    """A 40x40 patch of plain grass around ``point``: green hue, little variation."""
    region = Region(point.x - GRASS_HALF, point.y - GRASS_HALF, 2 * GRASS_HALF, 2 * GRASS_HALF)
    if not (
        region.x >= 0
        and region.y >= 0
        and region.x + region.w <= FRAME.width
        and region.y + region.h <= FRAME.height
    ):
        return GrassVerdict(False, "the grass patch leaves the frame")
    patch = np.ascontiguousarray(region.crop(frame))
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    green = (
        (hue >= GRASS_HUE[0])
        & (hue <= GRASS_HUE[1])
        & (sat >= GRASS_MIN_SATURATION)
        & (val >= GRASS_MIN_VALUE)
    )
    share = float(green.mean())
    spread = float(patch.reshape(-1, 3).std(axis=0).max())
    if share < GRASS_MIN_SHARE or spread > GRASS_MAX_STD:
        why = f"not plain grass (share {share:.2f}, spread {spread:.1f})"
        return GrassVerdict(False, why, share)
    return GrassVerdict(True, "", share)
