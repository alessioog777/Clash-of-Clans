"""The obstacles of the zoomed-out village: bushes, mushrooms, trunks, trees, gem boxes. Pure.

Every kind has two looks, plain (captures of 16.-21.12.) and snow (since 22.12.); a
template of one look does not find the other, so both sets are searched. A third set
("new", 23.12.) holds what came later (``PICTURES``): the gem box under its rainbow, the
large tree deep in snow and the "2026 Clashmas Tree" of the event. The templates are
small rectangular crops (grass around the obstacle included) of frames whose scale
``upgrade_view.view_fit`` measured (``LOOKS``); they are resized to the scale of the view
at hand, so nothing is found without a view.

Measured on 33 village frames of 16.-22.12. (scales 1.0 to 1.055): 26 to 35 of about 40
obstacles per frame are found; the best score that was no obstacle is 0.73 for a trunk
and 0.68 for any other kind. Troops, snowflakes and collect bubbles in front of an
obstacle hide it for a while: that is a miss, never a wrong hit.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.collect import Bubble
from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_layout import FRAME, TOP_STRIP, ZOOM_POINT
from cocbot.upgrade_view import ViewFit
from cocbot.vision import TEMPLATES_DIR, load_template

TEMPLATE_DIR = "obstacles"
# The looks and the scale of the frame each set was cut from (20261222-163929 "e14" and
# 20261221-104639 "view"; "new": the village of 23.12., 18:00).
LOOKS = {"snow": 1.02, "plain": 1.01, "new": 1.055}
# The lowest score of each kind (of one picture alone: ``PICTURE_MIN``).
KINDS = {
    "bush": 0.72,
    "mushroom": 0.72,
    "trunk_a": 0.78,
    "trunk_b": 0.78,
    "log": 0.72,
    "fir": 0.72,
    "tree": 0.72,
    # Seen once (23.12.); the best score that was none is 0.66 in 316 frames.
    "gem_box": 0.72,
    "clashmas_tree": 0.64,
}
# Measured on 899 village frames of 16.-23.12.: every hit of the "new" gem box from 0.66 on
# is a real box (the best other thing 0.59), every one of the Clashmas tree from 0.62 on a
# real one; snowy rocks and forest score up to 0.77 for the "new" tree, the tree itself 0.95.
PICTURE_MIN = {("new", "gem_box"): 0.66, ("new", "tree"): 0.82}
# Trees of an event: gone for good once removed, so only on request (``remove_event_trees``).
EVENT_KINDS = ("clashmas_tree",)
_BOTH_LOOKS = ("bush", "mushroom", "trunk_a", "trunk_b", "log", "fir", "tree")
# Every template: its look and its kind.
PICTURES = (
    *((look, kind) for look in ("snow", "plain") for kind in _BOTH_LOOKS),
    ("snow", "gem_box"),
    ("new", "gem_box"),
    ("new", "tree"),
    ("new", "clashmas_tree"),
)
# The map between the HUD columns, and its upper corner between the player's name and the
# counters: zoomed out, a tree stood there at y 48 (23.12.).
SEARCH = (Region(100, 100, 1000, 600), Region(TOP_STRIP.x, 0, TOP_STRIP.w, 145))
# Two hits closer than this are one obstacle.
SAME_PLACE = (12, 14)
# ``still_there``: the obstacle at most this far from where it was found.
STILL_PX = 3


@dataclass(frozen=True)
class Obstacle:
    kind: str
    point: Point
    score: float
    look: str

    def reference(self, fit: ViewFit) -> tuple[float, float]:
        """Where the obstacle lies in the reference view (the inverse of ``fit.map``)."""
        return (
            (self.point.x - ZOOM_POINT.x - fit.dx) / fit.scale + ZOOM_POINT.x,
            (self.point.y - ZOOM_POINT.y - fit.dy) / fit.scale + ZOOM_POINT.y,
        )


def lowest_score(look: str, kind: str) -> float:
    return PICTURE_MIN.get((look, kind), KINDS[kind])


@cache
def _scaled(look: str, kind: str, scale: float) -> np.ndarray:
    image = load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{look}_{kind}.png").image
    factor = scale / LOOKS[look]
    height, width = image.shape[:2]
    size = (round(width * factor), round(height * factor))
    if size == (width, height):
        return image
    method = cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, size, interpolation=method)


def _match(crop: Frame, image: np.ndarray) -> np.ndarray:
    result = cv2.matchTemplate(crop, image, cv2.TM_CCOEFF_NORMED)
    return np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)


def _hits(frame: Frame, look: str, kind: str, scale: float, area: Region) -> list[Obstacle]:
    image = _scaled(look, kind, scale)
    height, width = image.shape[:2]
    result = _match(area.crop(frame), image)
    found = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < lowest_score(look, kind):
            return found
        point = Point(area.x + int(x) + width // 2, area.y + int(y) + height // 2)
        found.append(Obstacle(kind, point, float(score), look))
        result[max(y - 10, 0) : y + 11, max(x - 10, 0) : x + 11] = -1.0


def _inside(point: Point, box: Region) -> bool:
    return box.x <= point.x < box.x + box.w and box.y <= point.y < box.y + box.h


def find_obstacles(frame: Frame, fit: ViewFit, bubbles: Sequence[Bubble] = ()) -> list[Obstacle]:
    """Every obstacle of ``frame`` in the view ``fit``, best score first. One whose middle
    lies under a collect ``bubble`` is left out: a tap there would collect."""
    if not fit.ok or frame.shape[:2] != (FRAME.height, FRAME.width):
        return []
    hits = [
        hit
        for look, kind in PICTURES
        for area in SEARCH
        for hit in _hits(frame, look, kind, fit.scale, area)
    ]
    kept: list[Obstacle] = []
    for hit in sorted(hits, key=lambda h: h.score, reverse=True):
        if any(_inside(hit.point, bubble.box) for bubble in bubbles):
            continue
        if all(
            abs(hit.point.x - other.point.x) > SAME_PLACE[0]
            or abs(hit.point.y - other.point.y) > SAME_PLACE[1]
            for other in kept
        ):
            kept.append(hit)
    return kept


def still_there(frame: Frame, fit: ViewFit, obstacle: Obstacle) -> bool:
    """Whether ``frame`` (in the view ``fit``) shows ``obstacle`` where it was found."""
    if not fit.ok or frame.shape[:2] != (FRAME.height, FRAME.width):
        return False
    image = _scaled(obstacle.look, obstacle.kind, fit.scale)
    height, width = image.shape[:2]
    left = obstacle.point.x - width // 2 - STILL_PX
    top = obstacle.point.y - height // 2 - STILL_PX
    crop = frame[
        max(top, 0) : top + height + 2 * STILL_PX, max(left, 0) : left + width + 2 * STILL_PX
    ]
    if crop.shape[0] < height or crop.shape[1] < width:
        return False
    return float(_match(crop, image).max()) >= lowest_score(obstacle.look, obstacle.kind)
