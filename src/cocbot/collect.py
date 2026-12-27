"""Finding the collect bubbles above mines, collectors and drills. Pure: no I/O.

A bubble is a small light speech bubble with a resource icon. It is found by masked
template matching inside a safe region of the frame and then verified by the colour of
its icon. Whether a verified bubble may be tapped is decided here as well: only when it
lies clear of the border of the safe region and of every excluded HUD area.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from cocbot import scaled
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size

# Peaks closer than this (in x and in y) are the same bubble.
SAME_PLACE_PX = 20
# The sizes a bubble is searched at, relative to its template (cut on the default view
# after loading). 0.95: the village `cocbot upgrade` leaves zoomed out, 1.025..1.05 times
# smaller than the default view. Measured on the positive crops shrunk to 0.976, 0.952 and
# 0.93: 0.83..0.99 with the 0.95 templates; the full-size templates score 0.79..0.88 at
# 0.976 and find nothing at 0.952. The 0.95 templates find no full-size bubble; on 129
# village captures at the default view both scales together find what 1.0 alone found.
# 0.77: the village zoomed out as far as it goes, where the menu and the obstacle routine
# leave it (live 23.12.: 13 full mines and collectors on screen, none found at 1.0 and 0.95,
# all of them at 0.77 with 0.82 or more). A bubble with a red frame (storage full) is not
# found at any size: there is nothing to collect.
BUBBLE_SCALES = (1.0, 0.95, 0.77)
# 0.85: the view after a start on a 16:9 screen, where the map is 1.1 times larger (27.12.:
# found with 0.80 and more in five pictures, at the other sizes none).
WIDE_BUBBLE_SCALES = (1.0, 0.95, 0.85, 0.77)

_GREEN = (0, 200, 0)
_YELLOW = (0, 220, 255)
_RED = (0, 0, 255)


@dataclass(frozen=True)
class BubbleKind:
    name: str
    image: Frame  # BGR template of the bubble body
    mask: Frame  # uint8, three channels, non-zero where the template counts
    icon_min: tuple[int, int, int]  # BGR
    icon_max: tuple[int, int, int]  # BGR


@dataclass(frozen=True)
class CollectLayout:
    kinds: tuple[BubbleKind, ...]
    safe_region: Region
    exclusions: tuple[Region, ...]
    margin: int
    min_score: float
    # Where the resource icon sits inside the bubble box.
    icon_probe: Region
    # Fill colour (BGR) of the game's dialogs. A connected patch of it in the safe region
    # that is larger than ``overlay_max_area`` pixels means something covers the village.
    overlay_color: tuple[int, int, int]
    overlay_tolerance: int
    overlay_max_area: int


@dataclass(frozen=True)
class Bubble:
    kind: str
    box: Region
    score: float
    tappable: bool
    # Why the bubble must not be tapped; empty for a tappable one.
    reason: str

    def center(self) -> Point:
        """The tap point: the middle of the bubble body."""
        return Point(self.box.x + self.box.w // 2, self.box.y + (self.box.h - 1) // 2)


def _intersects(a: Region, b: Region) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def _contains(outer: Region, inner: Region) -> bool:
    return (
        inner.x >= outer.x
        and inner.y >= outer.y
        and inner.x + inner.w <= outer.x + outer.w
        and inner.y + inner.h <= outer.y + outer.h
    )


def _skip_reason(box: Region, layout: CollectLayout) -> str:
    grown = Region(
        box.x - layout.margin,
        box.y - layout.margin,
        box.w + 2 * layout.margin,
        box.h + 2 * layout.margin,
    )
    if not _contains(layout.safe_region, grown):
        return "too close to the border of the safe region"
    if any(_intersects(grown, exclusion) for exclusion in layout.exclusions):
        return "inside an excluded area"
    return ""


_SCALED: dict[tuple[int, float], tuple[Frame, Frame, Frame]] = {}


def _at_scale(kind: BubbleKind, scale: float) -> tuple[Frame, Frame]:
    """Template and mask of ``kind`` at ``scale`` (kept; the entry holds the source)."""
    if scale == 1.0:
        return kind.image, kind.mask
    key = (id(kind.image), scale)
    entry = _SCALED.get(key)
    if entry is None or entry[0] is not kind.image:
        height, width = kind.image.shape[:2]
        size = (round(width * scale), round(height * scale))
        image = cv2.resize(kind.image, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(kind.mask, size, interpolation=cv2.INTER_NEAREST)
        entry = _SCALED[key] = (kind.image, image, mask)
    return entry[1], entry[2]


def _scaled_probe(probe: Region, scale: float) -> Region:
    return Region(
        round(probe.x * scale),
        round(probe.y * scale),
        max(1, round(probe.w * scale)),
        max(1, round(probe.h * scale)),
    )


def _icon_ok(frame: Frame, box: Region, kind: BubbleKind, probe: Region) -> bool:
    x, y = box.x + probe.x, box.y + probe.y
    pixels = frame[y : y + probe.h, x : x + probe.w].reshape(-1, 3)
    median = np.median(pixels, axis=0)
    return all(kind.icon_min[c] <= median[c] <= kind.icon_max[c] for c in range(3))


def _peaks(roi: Frame, image: Frame, mask: Frame, min_score: float) -> list[tuple[int, int, float]]:
    """Local maxima of the masked correlation of ``image`` in ``roi``: (x, y, score)."""
    result = cv2.matchTemplate(roi, image, cv2.TM_CCOEFF_NORMED, mask=mask)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0).clip(-1.0, 1.0)
    peaks: list[tuple[int, int, float]] = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < min_score:
            return peaks
        peaks.append((int(x), int(y), float(score)))
        result[
            max(0, y - SAME_PLACE_PX) : y + SAME_PLACE_PX + 1,
            max(0, x - SAME_PLACE_PX) : x + SAME_PLACE_PX + 1,
        ] = -1.0


def _safe_roi(frame: Frame, layout: CollectLayout) -> Frame:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    try:
        layout.safe_region.require_inside(Size(frame.shape[1], frame.shape[0]))
    except ValueError as exc:
        raise VisionError(f"safe region: {exc}") from exc
    return layout.safe_region.crop(frame)


def overlay_area(frame: Frame, layout: CollectLayout) -> int:
    """Pixels of the largest connected patch of the dialog fill colour in the safe region.

    The village itself has that colour only in specks; a dialog box is one big patch of
    it, whatever its size, text and buttons.
    """
    roi = _safe_roi(frame, layout).astype(np.int16)
    color = np.array(layout.overlay_color, dtype=np.int16)
    near = (np.abs(roi - color) <= layout.overlay_tolerance).all(axis=2).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(near, connectivity=4)
    return max((int(stats[label, cv2.CC_STAT_AREA]) for label in range(1, count)), default=0)


def is_covered(frame: Frame, layout: CollectLayout) -> bool:
    """Whether a dialog-like box lies over the village: then nothing must be tapped."""
    return overlay_area(frame, layout) > layout.overlay_max_area


def detect_bubbles(frame: Frame, layout: CollectLayout) -> list[Bubble]:
    """Return the verified bubbles in the safe region of ``frame``, best score first.

    Every returned bubble passed the shape match (at one of ``BUBBLE_SCALES``) and the
    icon colour check; ``tappable`` tells whether it also lies where a tap is allowed.
    """
    safe = layout.safe_region
    roi = _safe_roi(frame, layout)
    found: list[Bubble] = []
    if int(roi.max()) == int(roi.min()):
        return found
    for kind in layout.kinds:
        height, width = kind.image.shape[:2]
        if width > safe.w or height > safe.h:
            raise VisionError(f"bubble template {kind.name!r} is larger than the safe region")
        for scale in WIDE_BUBBLE_SCALES if scaled.wide() else BUBBLE_SCALES:
            image, mask = _at_scale(kind, scale)
            probe = _scaled_probe(layout.icon_probe, scale)
            for x, y, score in _peaks(roi, image, mask, layout.min_score):
                box = Region(safe.x + x, safe.y + y, image.shape[1], image.shape[0])
                if not _icon_ok(frame, box, kind, probe):
                    continue
                reason = _skip_reason(box, layout)
                found.append(Bubble(kind.name, box, score, not reason, reason))
    found.sort(key=lambda bubble: bubble.score, reverse=True)
    # One bubble per place: the best score wins (a kind may also fit another kind's body).
    bubbles: list[Bubble] = []
    for bubble in found:
        if all(
            abs(bubble.box.x - kept.box.x) > SAME_PLACE_PX
            or abs(bubble.box.y - kept.box.y) > SAME_PLACE_PX
            for kept in bubbles
        ):
            bubbles.append(bubble)
    return bubbles


def tap_order(
    bubbles: Sequence[Bubble], max_taps: int, skip_kinds: Sequence[str] = ()
) -> list[Bubble]:
    """The bubbles one pass would tap: the best tappable one per kind, best first.

    One tap collects every building of a kind, so a kind is never tapped twice.
    """
    chosen: list[Bubble] = []
    for bubble in sorted(bubbles, key=lambda item: item.score, reverse=True):
        if not bubble.tappable or bubble.kind in skip_kinds:
            continue
        if any(bubble.kind == other.kind for other in chosen):
            continue
        chosen.append(bubble)
    return chosen[: max(0, max_taps)]


def _outline(image: Frame, region: Region, color: tuple[int, int, int], thickness: int) -> None:
    cv2.rectangle(
        image,
        (region.x, region.y),
        (region.x + region.w - 1, region.y + region.h - 1),
        color,
        thickness,
    )


def annotate(frame: Frame, layout: CollectLayout, bubbles: Sequence[Bubble]) -> Frame:
    """Return a copy of ``frame`` with the tap rules and the found bubbles drawn in.

    Red outlines: safe region and exclusions. Green: a bubble that may be tapped (with its
    tap point). Yellow: a verified bubble that must not be tapped.
    """
    image = frame.copy()
    _outline(image, layout.safe_region, _RED, 1)
    for exclusion in layout.exclusions:
        _outline(image, exclusion, _RED, 1)
    for bubble in bubbles:
        color = _GREEN if bubble.tappable else _YELLOW
        _outline(image, bubble.box, color, 2)
        if bubble.tappable:
            center = bubble.center()
            cv2.drawMarker(image, (center.x, center.y), color, cv2.MARKER_CROSS, 9, 1)
        cv2.putText(
            image,
            f"{bubble.kind} {bubble.score:.2f}",
            (bubble.box.x, max(10, bubble.box.y - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            color,
            1,
            cv2.LINE_AA,
        )
    return image
