"""Deploy points that lie on refused ground of this village, moved out (``[edge_points]``).

The points of ``config/battle.toml`` are fixed pixels, the village is not: on 26 of 58
villages at least one of the 28 lay inside the red outline. Such a point, and no other, is
replaced by the first free tile further out on its own column, when

* every tile on the way is read as refused (an unknown one ends the search),
* the red line is seen on the edge that is crossed,
* that ground hangs together with the outside, at most ``MAX_OUT`` tiles away and at most
  ``LIMITS`` around the field.

"Refused" is what the picture shows, not what every tap meets: in the logged attacks of
23.12.2026 the game took 75 of 80 taps on such points, all within a tile of the line, and all
955 on points read as free. The only 5 lost taps were on refused ones. So the names in
``refused=`` need not turn up as ``attack_no_effect``, and a move saves a tap now and then.

Map and outline are measured on the zoomed out frame right before the first spell or troop
(``find_moves`` with ``EDGE_LIMIT_S``); nothing seen while the opponent was chosen is used,
the view may have moved since. ``check_edge_point`` is the last check of a new point:
``battle_layout.check_deploy_point`` measures against one fixed map and cannot judge it.
Without a map, an outline or an answer in time the fixed points stay. In mode "shadow" the
moves are only logged (``edge_points``).

``find_anchors`` (``[edge_points] anchor``) needs the map alone, no colours. The red line of
a base built out to its edge runs one tile outside the 44 tiles of the field, and hardly a
tile was read as refused further out (77 battles). Of the taps inside it the game took all
that were less than 0.87 tiles from free ground and none more than 1.2 away. In some views
the fixed points lie on the field itself, so on such a base nearly all are refused
(24.12.2026: 6 of 7). A point less than ``ANCHOR_BELOW`` deep, counted from the far side of
the field, goes straight out to ``ANCHOR_AT``, or as far as ``check_map_point`` allows but
not less than ``ANCHOR_MIN``, or where the map ends before that, at least ``ANCHOR_GAIN``
further out than it was. All others stay. Where both have a place for a point, this one
counts: the colours of a tile were misread now and then.
"""

import logging
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from cocbot.attack_edge import EdgeFinder, Moves, Name, places
from cocbot.battle_layout import BattleLayout, check_map_point
from cocbot.enemy_aim import limited
from cocbot.enemy_map import TILES, EnemyMap, load_sceneries, measure_enemy_map
from cocbot.enemy_outline import FREE, REFUSED, UNKNOWN, Outline, Tile, read_outline
from cocbot.errors import InputError
from cocbot.gaps_config import EdgePointsConfig
from cocbot.geometry import Frame, Point
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

EDGE_LIMIT_S = 1.0
MAX_OUT = 3
# Where troops can be put further out was not measured.
LIMITS = (-2, 45)
# From the border of its tile, in tiles: a tile is about 20 by 15 pixels.
MARGIN = 0.25
# How deep in its tile a new point lies, from the side of the base: the first that is allowed.
DEPTHS = (0.5, 0.32)
# One tile outwards, by edge.
OUTWARDS: Mapping[str, Tile] = {"sw": (0, 1), "ne": (0, -1), "se": (1, 0), "nw": (-1, 0)}
# Depths of ``find_anchors``, in tiles: 44 is the edge of the field, 45 the outermost red line.
ANCHOR_BELOW = 44.35
ANCHOR_AT = 44.6
ANCHOR_MIN = 44.3
ANCHOR_GAIN = 0.5
ANCHOR_STEP = 0.05


@dataclass(frozen=True)
class EdgeMoves:
    refused: tuple[Name, ...]  # the fixed points on refused ground
    moves: Moves
    unknown: tuple[Name, ...] = ()  # neither refused nor free: nothing is known of them


def depth(enemy_map: EnemyMap, edge: str, point: Point) -> float:
    """How far out ``point`` lies towards ``edge``, in tiles from the opposite side."""
    tx, ty = enemy_map.to_tile(point.x, point.y)
    return {"sw": ty, "se": tx, "nw": TILES - tx, "ne": TILES - ty}[edge]


def find_anchors(enemy_map: EnemyMap, battle: BattleLayout) -> Moves:
    """New places for the fixed points that lie inside the edge of the field, see above."""
    moves: Moves = {}
    for edge, side in battle.deploy.items():
        for number, point in enumerate(side.points, start=1):
            if depth(enemy_map, edge, point) < ANCHOR_BELOW:
                new = _anchored(enemy_map, edge, point, battle)
                if new is not None:
                    moves[edge, number] = new
    return moves


def _anchored(enemy_map: EnemyMap, edge: str, point: Point, battle: BattleLayout) -> Point | None:
    """The outermost place that is map and far enough out (see above), or None."""
    old, (sx, sy) = depth(enemy_map, edge, point), OUTWARDS[edge]
    tx, ty = enemy_map.to_tile(point.x, point.y)
    least = min(ANCHOR_MIN, old + ANCHOR_GAIN)
    for back in range(int((ANCHOR_AT - least) / ANCHOR_STEP + 1e-6) + 1):
        out = ANCHOR_AT - back * ANCHOR_STEP - old
        x, y = enemy_map.to_pixel(tx + sx * out, ty + sy * out)
        new = Point(round(x), round(y))
        try:
            check_map_point(new, battle.size, battle.map, battle.hud)
        except InputError:
            continue
        return new
    return None


def _tile(enemy_map: EnemyMap, point: Point) -> Tile:
    tx, ty = enemy_map.to_tile(point.x, point.y)
    return math.floor(tx), math.floor(ty)


def next_free(outline: Outline, edge: str, start: Tile) -> Tile | None:
    """The first free tile outwards from the refused tile ``start``, by the rules above."""
    if outline.state(start) != REFUSED:
        return None
    step, last = OUTWARDS[edge], start
    for _ in range(MAX_OUT):
        tile = last[0] + step[0], last[1] + step[1]
        state = outline.state(tile)
        if state == FREE:
            return tile if _usable(outline, edge, tile) and outline.has_line(last, tile) else None
        if state != REFUSED:
            return None
        last = tile
    return None


def _usable(outline: Outline, edge: str, tile: Tile) -> bool:
    step = OUTWARDS[edge]
    # On the half of the field that the edge names.
    beyond = sum((v + 0.5 - TILES / 2) * s for v, s in zip(tile, step, strict=True))
    return (
        outline.state(tile) == FREE
        and outline.is_outside(tile)
        and all(LIMITS[0] <= v <= LIMITS[1] for v in tile)
        and beyond > 0
    )


def check_edge_point(
    point: Point, edge: str, enemy_map: EnemyMap, outline: Outline, battle: BattleLayout
) -> None:
    """Raise ``InputError`` unless ``point`` is a map point outside every display and well
    inside a tile that takes troops at ``edge``, on the map measured on this frame."""
    check_map_point(point, battle.size, battle.map, battle.hud)
    where = f"edge point ({point.x}, {point.y})"
    if edge not in OUTWARDS or not _usable(outline, edge, _tile(enemy_map, point)):
        raise InputError(f"{where} is not on free ground outside the {edge} edge")
    for value in enemy_map.to_tile(point.x, point.y):
        if not MARGIN <= value - math.floor(value) <= 1 - MARGIN:
            raise InputError(f"{where} is too close to the border of its tile")


def _place(
    tile: Tile, edge: str, enemy_map: EnemyMap, outline: Outline, battle: BattleLayout
) -> tuple[Point | None, str]:
    """The middle of ``tile``, or when that is off the map ``battle_layout`` knows (where
    it ends differs by up to a tile per village) a place nearer to the base; or why not."""
    why = ""
    for depth in DEPTHS:
        # From the middle towards the base.
        back = 0.5 - depth
        x, y = enemy_map.to_pixel(
            *(v + 0.5 - s * back for v, s in zip(tile, OUTWARDS[edge], strict=True))
        )
        point = Point(round(x), round(y))
        try:
            check_edge_point(point, edge, enemy_map, outline, battle)
        except InputError as exc:
            why = " ".join(str(exc).split())
        else:
            return point, ""
    return None, why


def find_moves(outline: Outline, enemy_map: EnemyMap, battle: BattleLayout) -> EdgeMoves:
    refused: list[Name] = []
    unknown: list[Name] = []
    moves: Moves = {}
    for edge, side in battle.deploy.items():
        for number, point in enumerate(side.points, start=1):
            start = _tile(enemy_map, point)
            state = outline.state(start)
            if state == UNKNOWN:
                unknown.append((edge, number))
            if state != REFUSED:
                continue
            refused.append((edge, number))
            tile = next_free(outline, edge, start)
            if tile is None:
                continue
            new, why = _place(tile, edge, enemy_map, outline, battle)
            if new is None:
                name = f"{edge}{number}"
                log.info(format_event("edge_point_left_out", point=name, why=why))
            else:
                moves[edge, number] = new
    return EdgeMoves(tuple(refused), moves, tuple(unknown))


def _names(names: Iterable[Name]) -> str:
    return ",".join(f"{edge}{number}" for edge, number in names) or "-"


def edge_finder(
    cfg: EdgePointsConfig, battle: BattleLayout, limit_s: float = EDGE_LIMIT_S
) -> EdgeFinder | None:
    """None when it is off. Loads its scenery at once: a broken file ends the start, not a
    battle. The finder never raises and never takes longer than ``limit_s``."""
    if cfg.mode == cfg.anchor == "off":
        return None
    sceneries = load_sceneries()

    def find(asked: tuple[Frame, list[Moves]]) -> EdgeMoves | str:
        frame, anchors = asked
        enemy_map = measure_enemy_map(frame, sceneries)
        if enemy_map is None:
            return "no_map"
        if cfg.anchor != "off":
            # Handed over at once: they count even when the outline comes too late.
            anchors.append(find_anchors(enemy_map, battle))
        if cfg.mode == "off":
            return "off"
        outline = read_outline(frame, enemy_map)
        return "no_outline" if outline is None else find_moves(outline, enemy_map, battle)

    within = limited(find, limit_s, "edge_read")

    def moves(frame: Frame) -> Moves:
        anchors: list[Moves] = []
        try:
            found = within((frame, anchors)) or "not_read"
        except Exception as exc:  # no thread could be started
            found = type(exc).__name__
        # Once: a late search may still hand them over while this runs.
        anchored = anchors[0] if anchors else None
        if cfg.anchor != "off":
            seen = {"why": found} if anchored is None else {"moved": places(anchored)}
            log.info(format_event("edge_anchor", mode=cfg.anchor, **seen))
        if anchored is None or cfg.anchor != "use":
            anchored = {}
        return {**(read(found) if cfg.mode != "off" else {}), **anchored}

    def read(found: EdgeMoves | str) -> Moves:
        if isinstance(found, str):
            log.info(format_event("edge_points", mode=cfg.mode, why=found))
            return {}
        log.info(
            format_event(
                "edge_points",
                mode=cfg.mode,
                refused=_names(found.refused),
                moved=places(found.moves),
                unknown=_names(found.unknown),
            )
        )
        return found.moves if cfg.mode == "use" else {}

    return moves
