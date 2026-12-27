"""Strict validation and red-line computation for Home Village layouts."""

from functools import lru_cache

from cocdata import GameData, load_game_data
from coclayout.models import GRID_SIZE, Layout, Placement


class LayoutValidationError(ValueError):
    """Raised when a Layout violates map bounds, overlap, or Town Hall count rules."""


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def entity_footprint(entity_id: str, game_data: GameData) -> tuple[int, int]:
    """Return ``(width, height)`` footprint in tiles for a building or trap ID."""
    if entity_id in game_data.buildings:
        return game_data.buildings[entity_id].footprint
    if entity_id in game_data.traps:
        return game_data.traps[entity_id].footprint
    raise LayoutValidationError(f"Unknown entity_id {entity_id!r} not found in cocdata")


def is_trap(entity_id: str, game_data: GameData) -> bool:
    """Return True if ``entity_id`` is a trap in ``game_data``."""
    return entity_id in game_data.traps


def validate_layout(layout: Layout, game_data: GameData | None = None) -> None:
    """Validate grid bounds, zero overlaps, and exact TH building/trap/wall counts."""
    if not isinstance(layout, Layout):
        raise LayoutValidationError(f"layout must be a Layout, got {type(layout).__name__}")
    gd = _default_game_data() if game_data is None else game_data

    th = layout.town_hall_level
    if th not in gd.town_hall_limits:
        raise LayoutValidationError(f"Unsupported town_hall_level: {th!r}")
    th_limits = gd.town_hall_limits[th]

    occupied: dict[tuple[int, int], str] = {}
    instances_by_id: dict[str, list[int]] = {}

    for p in layout.placements:
        if not isinstance(p, Placement):
            raise LayoutValidationError(
                f"Placement entry must be a Placement, got {type(p).__name__}"
            )
        eid = p.entity_id
        if eid == "wall":
            raise LayoutValidationError(
                "Walls must be placed in Layout.walls, not Layout.placements"
            )
        if eid in gd.buildings:
            limit = th_limits.buildings.get(eid)
        elif eid in gd.traps:
            limit = th_limits.traps.get(eid)
        else:
            raise LayoutValidationError(f"Unknown entity_id {eid!r} in Layout.placements")

        if limit is None or limit.max_count == 0:
            raise LayoutValidationError(f"Entity {eid!r} is not allowed at TH{th}")
        if p.level is not None and p.level > limit.max_level:
            raise LayoutValidationError(
                f"Placement {eid}#{p.instance} level {p.level} exceeds TH{th} max_level "
                f"{limit.max_level}"
            )

        w, h = entity_footprint(eid, gd)
        if p.x < 0 or p.y < 0 or p.x + w > GRID_SIZE or p.y + h > GRID_SIZE:
            raise LayoutValidationError(
                f"Placement {eid}#{p.instance} at ({p.x}, {p.y}) with footprint {w}x{h} "
                f"extends outside {GRID_SIZE}x{GRID_SIZE} grid"
            )
        label = f"{eid}#{p.instance}"
        for dy in range(h):
            for dx in range(w):
                tile = (p.x + dx, p.y + dy)
                if tile in occupied:
                    raise LayoutValidationError(
                        f"Overlap at tile {tile} between {occupied[tile]} and {label}"
                    )
                occupied[tile] = label
        instances_by_id.setdefault(eid, []).append(p.instance)

    # Validate exact counts and contiguous 1..N instance numbering for buildings and traps.
    for eid, limit in th_limits.buildings.items():
        if eid == "wall":
            continue
        actual = sorted(instances_by_id.get(eid, []))
        expected = list(range(1, limit.max_count + 1))
        if actual != expected:
            raise LayoutValidationError(
                f"TH{th} building {eid!r} requires exact count {limit.max_count} "
                f"(instances 1..{limit.max_count}), got {len(actual)} ({actual[:5]})"
            )

    for eid, limit in th_limits.traps.items():
        actual = sorted(instances_by_id.get(eid, []))
        expected = list(range(1, limit.max_count + 1))
        if actual != expected:
            raise LayoutValidationError(
                f"TH{th} trap {eid!r} requires exact count {limit.max_count} "
                f"(instances 1..{limit.max_count}), got {len(actual)} ({actual[:5]})"
            )

    # Validate walls: <= allowed count, distinct, inside grid, no overlap with buildings/traps.
    max_walls = th_limits.buildings["wall"].max_count
    if len(layout.walls) > max_walls:
        raise LayoutValidationError(
            f"TH{th} allows at most {max_walls} walls, got {len(layout.walls)}"
        )
    seen_walls: set[tuple[int, int]] = set()
    for idx, coord in enumerate(layout.walls):
        if len(coord) != 2 or type(coord[0]) is not int or type(coord[1]) is not int:
            raise LayoutValidationError(f"Wall[{idx}] must be a (int, int) pair, got {coord!r}")
        wx, wy = coord
        if wx < 0 or wy < 0 or wx >= GRID_SIZE or wy >= GRID_SIZE:
            raise LayoutValidationError(
                f"Wall[{idx}] at ({wx}, {wy}) is outside {GRID_SIZE}x{GRID_SIZE} grid"
            )
        if coord in seen_walls:
            raise LayoutValidationError(f"Duplicate wall coordinate at {coord}")
        if coord in occupied:
            raise LayoutValidationError(f"Wall at {coord} overlaps {occupied[coord]}")
        seen_walls.add(coord)
        occupied[coord] = f"wall({wx},{wy})"


def compute_red_line(
    layout: Layout,
    game_data: GameData | None = None,
) -> list[list[bool]]:
    """Return 44x44 boolean grid where True marks deployment-forbidden red-line tiles.

    Buildings and walls block deployment on their own tiles plus a 1-tile
    Chebyshev border around them. Traps are hidden and do NOT block deployment.
    """
    gd = _default_game_data() if game_data is None else game_data
    blocked = [[False] * GRID_SIZE for _ in range(GRID_SIZE)]

    for p in layout.placements:
        if p.entity_id in gd.traps:
            continue
        w, h = gd.buildings[p.entity_id].footprint
        x0 = max(0, p.x - 1)
        y0 = max(0, p.y - 1)
        x1 = min(GRID_SIZE - 1, p.x + w)
        y1 = min(GRID_SIZE - 1, p.y + h)
        for ty in range(y0, y1 + 1):
            row = blocked[ty]
            for tx in range(x0, x1 + 1):
                row[tx] = True

    for wx, wy in layout.walls:
        x0 = max(0, wx - 1)
        y0 = max(0, wy - 1)
        x1 = min(GRID_SIZE - 1, wx + 1)
        y1 = min(GRID_SIZE - 1, wy + 1)
        for ty in range(y0, y1 + 1):
            row = blocked[ty]
            for tx in range(x0, x1 + 1):
                row[tx] = True

    return blocked
