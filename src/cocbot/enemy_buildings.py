"""The buildings of an enemy village that decide the side of an attack, by tile.

Once the map of a frame is measured (``enemy_map``) a building can only stand on whole
tiles, so its picture is compared at those cells alone: per kind one patch per cell
against every stored look (assets/enemy/buildings.npz: looks of 18 villages of town hall
10 to 12, of 59 more only their air defenses, cut and measured by
``scripts/build_enemy_templates.py``).

Every look has a threshold of its own, above the best score it reached on any wrong cell
of those villages; one threshold for all gave hundreds of wrong hits. What stays below is
left out: a building that is missing here may well stand there. A kind found more often
than a village can have it is contradictory and left out as a whole. Reads a frame, sends
nothing.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

from cocbot.enemy_map import ASSET_ERRORS, CANONICAL_TOP, ENEMY_DIR, TILE_X, TILE_Y, TILES, EnemyMap
from cocbot.errors import VisionError
from cocbot.geometry import Frame

TEMPLATES_FILE = ENEMY_DIR / "buildings.npz"
# Confidence of a score right at the threshold; a perfect score has 1.
MIN_CONFIDENCE = 0.6
# The canonical picture is compared at half its size, with a rim for cells at the edge.
_HALF = 2
_PAD = 20
# Centres of two buildings may come this much closer than their sizes allow (in tiles).
_OVERLAP_SLACK = 0.6

Floats = npt.NDArray[np.float32]


@dataclass(frozen=True)
class Kind:
    """What is fixed for one kind of building."""

    size: int  # tiles along one side
    height: float  # the middle of its picture above the middle of its tiles, px at scale 1
    half: tuple[int, int]  # half width and height of its patch, px of the halved picture
    most: int | None = None  # a village never has more of them
    of: str | None = None  # another look of this kind, reported and counted as that one


KINDS: Mapping[str, Kind] = {
    "town_hall": Kind(4, 14.5, (13, 12), 1),
    "air_defense": Kind(3, 14.0, (7, 9)),
    # Up to about level 7 it is half as high: in the patch above there is mostly ground, so
    # that a mortar or a single wall scored as high as the right look (0.93, 23.12.).
    "low_air_defense": Kind(3, 4.0, (6, 6), of="air_defense"),
    "inferno_tower": Kind(2, 12.0, (6, 9)),
    "x_bow": Kind(3, 4.0, (9, 7)),
    "eagle_artillery": Kind(4, 10.0, (11, 10), 1),
    "air_sweeper": Kind(2, 7.0, (6, 7)),
    "wizard_tower": Kind(3, 9.0, (8, 10)),
    "archer_tower": Kind(3, 14.5, (8, 10)),
    "gold_storage": Kind(3, 8.0, (10, 8)),
    "elixir_storage": Kind(3, 11.0, (10, 10)),
    "dark_elixir_storage": Kind(3, 10.0, (8, 9), 1),
    # Looks like the towers above; as a kind of its own it is not mistaken for one.
    "bomb_tower": Kind(3, 11.5, (6, 9)),
}


def _rule(kind: str | Kind) -> Kind:
    """A name is one of ``KINDS``; readers with kinds of their own (``war_base``) give those."""
    return KINDS[kind] if isinstance(kind, str) else kind


def reported(kind: str) -> str:
    """The kind of building that a look of ``kind`` shows."""
    return KINDS[kind].of or kind


@dataclass(frozen=True)
class FoundBuilding:
    """One building: its kind, its middle in tiles and how clear it is (0.6 to 1); ``low``
    when it has the look of a low level (``Kind.of``)."""

    kind: str
    tx: float
    ty: float
    confidence: float
    low: bool = False


@dataclass(frozen=True)
class Looks:
    """The stored looks of one kind."""

    patterns: Floats  # (n, pixels), normalised
    thresholds: Floats  # (n,)
    villages: npt.NDArray[np.str_]  # (n,) the labelled village a look was cut from


@dataclass(frozen=True)
class EnemyTemplates:
    looks: Mapping[str, Looks]

    def without(self, village: str) -> "EnemyTemplates":
        """Without the looks of one village, to try that village on the others."""
        kept = {}
        for kind, looks in self.looks.items():
            keep = looks.villages != village
            kept[kind] = replace(
                looks,
                patterns=looks.patterns[keep],
                thresholds=looks.thresholds[keep],
                villages=looks.villages[keep],
            )
        return EnemyTemplates(kept)


@cache
def cells(kind: str | Kind) -> npt.NDArray[np.float64]:
    """Every middle a building of ``kind`` can have, (n, 2) in tiles."""
    half = _rule(kind).size / 2
    line = np.arange(half, TILES - half + 0.1)
    return np.array([(tx, ty) for tx in line for ty in line])


@cache
def patch_weight(kind: str | Kind) -> Floats:
    """An ellipse with a soft edge: the corners of a patch belong to the neighbours."""
    hw, hh = _rule(kind).half
    y, x = np.mgrid[-hh:hh, -hw:hw] + 0.5
    weight = np.sqrt(np.clip(1.35 - ((x / hw) ** 2 + (y / hh) ** 2), 0, 1))
    return np.repeat(weight[..., None], 3, 2).ravel().astype(np.float32)


def compare_picture(frame: Frame, enemy_map: EnemyMap) -> npt.NDArray[np.uint8]:
    """The picture the patches are cut from: canonical, halved, with a rim."""
    upright = enemy_map.canonical(frame)
    size = (upright.shape[1] // _HALF, upright.shape[0] // _HALF)
    small = cv2.resize(upright, size, interpolation=cv2.INTER_AREA)
    return cv2.copyMakeBorder(small, _PAD, _PAD, _PAD, _PAD, cv2.BORDER_REPLICATE)


def cut_patches(
    picture: npt.NDArray[np.uint8], kind: str | Kind, at: npt.NDArray[np.float64]
) -> npt.NDArray[np.uint8]:
    """The raw patches (n, height, width, 3) of ``kind`` for the middles ``at``."""
    rule = _rule(kind)
    hw, hh = rule.half
    x = CANONICAL_TOP.x + (at[:, 0] - at[:, 1]) * TILE_X
    y = CANONICAL_TOP.y + (at[:, 0] + at[:, 1]) * TILE_Y - rule.height
    column = np.rint(x / _HALF - 0.25).astype(int) + _PAD
    row = np.rint(y / _HALF - 0.25).astype(int) + _PAD
    dy, dx = np.mgrid[-hh:hh, -hw:hw]
    return picture[row[:, None, None] + dy, column[:, None, None] + dx]


def normalised(patches: npt.NDArray[np.uint8], kind: str | Kind) -> Floats:
    """Patches as weighted vectors of mean 0 and length 1: their products are scores."""
    weight = patch_weight(kind)
    flat = patches.reshape(len(patches), -1).astype(np.float32)
    flat -= (flat @ weight)[:, None] / weight.sum()
    flat *= np.sqrt(weight)
    return flat / (np.linalg.norm(flat, axis=1, keepdims=True) + 1e-3)


def load_enemy_templates(path: Path = TEMPLATES_FILE) -> EnemyTemplates:
    looks = {}
    try:
        with np.load(path, allow_pickle=False) as data:
            for kind, rule in KINDS.items():
                patches, thresholds = data[f"{kind}.patches"], data[f"{kind}.thresholds"]
                villages = data[f"{kind}.villages"]
                hw, hh = rule.half
                if (
                    patches.dtype != np.uint8
                    or patches.shape != (len(patches), 2 * hh, 2 * hw, 3)
                    or thresholds.shape != (len(patches),)
                    or villages.shape != (len(patches),)
                    or not np.all((thresholds > 0) & (thresholds < 1))
                ):
                    raise VisionError(f"{path}: the looks of {kind} are not valid")
                looks[kind] = Looks(
                    normalised(patches, kind), thresholds.astype(np.float32), villages
                )
    except ASSET_ERRORS as exc:
        raise VisionError(f"cannot read the enemy buildings {path}: {exc}") from exc
    return EnemyTemplates(looks)


def find_enemy_buildings(
    frame: Frame, enemy_map: EnemyMap, templates: EnemyTemplates
) -> tuple[FoundBuilding, ...]:
    """The buildings that are clear on ``frame``, the best score first."""
    picture = compare_picture(frame, enemy_map)
    hits: list[tuple[float, FoundBuilding]] = []
    for kind, looks in templates.looks.items():
        if len(looks.thresholds) == 0:
            continue
        at = cells(kind)
        scores = normalised(cut_patches(picture, kind, at), kind) @ looks.patterns.T
        above = scores - looks.thresholds
        best = above.argmax(axis=1)
        for cell in np.flatnonzero(above.max(axis=1) >= 0):
            score = float(scores[cell, best[cell]])
            threshold = float(looks.thresholds[best[cell]])
            clear = min(1.0, max(0.0, (score - threshold) / (1 - threshold)))
            confidence = MIN_CONFIDENCE + (1 - MIN_CONFIDENCE) * clear
            tx, ty = (float(v) for v in at[cell])
            low = KINDS[kind].of is not None
            hits.append((score, FoundBuilding(reported(kind), tx, ty, confidence, low)))
    hits.sort(key=lambda hit: hit[0], reverse=True)
    found: list[FoundBuilding] = []
    for _, hit in hits:
        if not any(_overlap(hit, other) for other in found):
            found.append(hit)
    counts = Counter(building.kind for building in found)
    return tuple(b for b in found if counts[b.kind] <= (KINDS[b.kind].most or len(found)))


def _overlap(a: FoundBuilding, b: FoundBuilding) -> bool:
    apart = max(abs(a.tx - b.tx), abs(a.ty - b.ty))
    return apart < (KINDS[a.kind].size + KINDS[b.kind].size) / 2 - _OVERLAP_SLACK
