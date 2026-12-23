"""The aim of an attack: the air defenses the spells take out before the first troop.

``make_aim`` puts together what finds the air defenses on the enemy village (``Finder``)
and what the spells of the army do (``attack_zap.plan_zaps``, with the damages of
``[zap]``). In mode "shadow" the spells it would drop are logged and none is aimed: the
battle runs as without an aim.

Only when all of them fall is it clear which ones to take. Else the middle of the map goes
first: an air defense there covers most of the village, one at the edge is met by the
troops early, while all of them live.
"""

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from cocbot.attack_battle import Aim
from cocbot.attack_zap import (
    EARTHQUAKE,
    LIGHTNING,
    MAX_TARGETS,
    Zap,
    ZapTarget,
    plan_zaps,
    spare_zaps,
)
from cocbot.battle_layout import check_map_point
from cocbot.errors import InputError
from cocbot.geometry import Frame, Point, Size
from cocbot.supervisor import format_event
from cocbot.zap_config import ZapConfig

log = logging.getLogger("cocbot.attack")

# The map lies tilted: a tile is this much wider than high on the screen (19.8 by 14.8
# pixels zoomed out). Without it a target above or below the middle seemed nearer to it.
TILE_WIDE = 19.8 / 14.8


@dataclass(frozen=True)
class Seen:
    """What a ``Finder`` saw: the middles of the air defenses and of the map, and of other
    defenses that shoot at flying troops, the most dangerous first."""

    air_defenses: Sequence[Point]
    middle: Point
    others: Sequence[Point] = ()


# The air defenses of a zoomed out enemy village; None when the village is not understood.
Finder = Callable[[Frame], Seen | None]


def _reachable(frame: Frame, points: Sequence[Point]) -> list[Point]:
    """The points a spell can be tapped on: not under the bar or the buttons. The battle
    skips the others, and their spells would fall on the fixed points of the plan."""
    size, kept = Size(frame.shape[1], frame.shape[0]), []
    for point in points:
        try:
            check_map_point(point, size)
        except InputError:
            continue
        kept.append(point)
    return kept


def _text(zaps: Sequence[Zap]) -> str:
    return ",".join(f"{z.unit}*{z.count}@{z.point.x}:{z.point.y}" for z in zaps) or "-"


def make_aim(cfg: ZapConfig, find: Finder, then: Aim | None = None) -> Aim | None:
    """``then`` (it saves the frame, say) sees every village, whatever the mode; its
    targets are not used. None when there is nothing to do."""
    if cfg.mode == "off":
        return then

    def aim(frame: Frame, spells: dict[str, int]) -> list[Zap]:
        if then is not None:
            then(frame, spells)
        seen = find(frame)
        if seen is None:
            log.info(format_event("attack_aim", mode=cfg.mode, why="village_not_understood"))
            return []
        near = sorted(
            seen.air_defenses,
            key=lambda p: (
                math.hypot(p.x - seen.middle.x, (p.y - seen.middle.y) * TILE_WIDE),
                p.x,
                p.y,
            ),
        )
        free = _reachable(frame, near)
        points = free[:MAX_TARGETS]
        bolts, quakes = spells.get(LIGHTNING, 0), spells.get(EARTHQUAKE, 0)
        zaps = plan_zaps(
            [ZapTarget(point, cfg.air_defense_hitpoints) for point in points],
            bolts=bolts,
            damage=cfg.lightning_damage,
            quakes=quakes,
            first=cfg.earthquake_percent / 100,
        )
        spare = spare_zaps(
            [*free, *_reachable(frame, seen.others)], zaps, bolts=bolts, quakes=quakes
        )
        log.info(
            format_event(
                "attack_aim",
                mode=cfg.mode,
                air_defenses=len(near),
                taken=len({zap.point for zap in zaps}),
                zaps=_text(zaps),
                spare=_text(spare),
            )
        )
        return [*zaps, *spare] if cfg.mode == "use" else []

    return aim
