"""Shadow mode of ``[gaps]``: which holes in the red outline of an accepted village would
have been worth a few Balloons. Only logs (``gap_seen``); sends nothing.

A gap is useful beside an air defense that the spells leave (they take the two nearest to
the middle, ``attack_aim``), when that is the nearest defense the bot recognises and lies
clearly nearer to the gap than to the open ground outside. Cannons, mortars and others are
not recognised, so there are fewer useful gaps than are logged.

The search runs after the decision for a village was made, in a thread of its own with
``GAP_LIMIT_S``: whatever happens here, the decision stays as it is.
"""

import logging
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from cocbot.enemy_aim import limited
from cocbot.enemy_buildings import FoundBuilding
from cocbot.enemy_map import TILES
from cocbot.enemy_outline import FIRST, Outline, Tile, read_outline
from cocbot.enemy_strength import AIR_DEFENSE, Judgement
from cocbot.gaps_config import GapsConfig
from cocbot.geometry import Frame
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.scout")

GAP_LIMIT_S = 1.0
# Air defenses the spells of the army take, those nearest to the middle.
ZAPPED = 2
# A gap this many tiles nearer than the open ground is worth it.
MIN_GAIN = 3.0
DEFENSES = frozenset(
    {
        AIR_DEFENSE,
        "inferno_tower",
        "x_bow",
        "eagle_artillery",
        "air_sweeper",
        "wizard_tower",
        "archer_tower",
        "bomb_tower",
    }
)

# Told of every village that is accepted, with what the judgement found on it.
Watch = Callable[[Frame, Judgement], None]


@dataclass(frozen=True)
class Gap:
    """The tile of one hole that lies nearest to an air defense."""

    tile: Tile
    size: int
    distance: float  # to that air defense, in tiles
    gain: float  # by how much it is nearer than the open ground
    zapped: bool
    nearest: bool  # no other recognised defense is nearer
    useful: bool


def rate_gaps(outline: Outline, buildings: Sequence[FoundBuilding], cfg: GapsConfig) -> list[Gap]:
    """Every hole of ``outline``, the best first; none without a known air defense."""
    middle = TILES / 2
    targets = sorted(
        ((b.tx, b.ty) for b in buildings if b.kind == AIR_DEFENSE),
        key=lambda at: (math.dist(at, (middle, middle)), at),
    )
    others = [(b.tx, b.ty) for b in buildings if b.kind in DEFENSES and b.kind != AIR_DEFENSE]
    open_ground = np.argwhere(outline.outside)[:, ::-1] + FIRST + 0.5
    if not targets or not len(open_ground):
        return []
    gaps = []
    for hole in outline.holes:
        distance, number, tile = min(
            (math.dist(target, (tx + 0.5, ty + 0.5)), number, (tx, ty))
            for number, target in enumerate(targets)
            for tx, ty in hole.tiles
        )
        apart = open_ground - np.array(targets[number])
        gain = float(np.hypot(apart[:, 0], apart[:, 1]).min()) - distance
        at = (tile[0] + 0.5, tile[1] + 0.5)
        nearest = all(math.dist(at, other) >= distance for other in others)
        zapped, size = number < ZAPPED, len(hole.tiles)
        useful = (
            nearest
            and not zapped
            and distance <= cfg.max_distance
            and gain >= MIN_GAIN
            and size >= cfg.min_tiles
        )
        gaps.append(Gap(tile, size, distance, gain, zapped, nearest, useful))
    return sorted(gaps, key=lambda gap: (not gap.useful, gap.distance, gap.tile))


def _seen(frame: Frame, judged: Judgement, cfg: GapsConfig) -> dict[str, object]:
    """The fields of the log line."""
    if judged.map is None:
        return {"why": "no_map"}
    outline = read_outline(frame, judged.map)
    if outline is None:
        return {"why": "no_outline"}
    fields: dict[str, object] = {
        "holes": len(outline.holes),
        "tiles": sum(len(hole.tiles) for hole in outline.holes),
    }
    gaps = rate_gaps(outline, judged.buildings, cfg)
    fields["useful"] = sum(gap.useful for gap in gaps)
    if gaps:
        best = gaps[0]
        fields |= {
            "best": f"{best.tile[0]}:{best.tile[1]}",
            "size": best.size,
            "air_defense_distance": round(best.distance, 1),
            "gain": round(best.gain, 1),
            "zapped": best.zapped,
            "nearest_defense": best.nearest,
        }
    return fields


def gap_watch(cfg: GapsConfig, limit_s: float = GAP_LIMIT_S) -> Watch | None:
    """None when it is off. The watch never raises and never takes longer than ``limit_s``."""
    if cfg.mode == "off":
        return None

    def find(case: tuple[Frame, Judgement]) -> dict[str, object]:
        started = time.monotonic()
        fields = _seen(*case, cfg)
        return {**fields, "took_ms": round((time.monotonic() - started) * 1000)}

    within = limited(find, limit_s, "gap_read")

    def watch(frame: Frame, judged: Judgement) -> None:
        try:
            fields = within((frame, judged))
        except Exception as exc:  # no thread could be started
            log.warning(format_event("gap_read", status="error", error=type(exc).__name__))
            return
        log.info(format_event("gap_seen", mode=cfg.mode, **(fields or {"why": "not_read"})))

    return watch
