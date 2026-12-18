"""Naive square and random valid baseline layout generators for benchmarking."""

import random
from functools import lru_cache

from cocdata import GameData, load_game_data
from coclayout.models import GRID_SIZE, Layout, LayoutMode, Placement
from coclayout.validation import entity_footprint, validate_layout


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def required_entities(
    th: int, gd: GameData
) -> tuple[list[tuple[str, int]], list[tuple[str, int]], int]:
    """Return ``(buildings, traps, max_walls)`` required for Town Hall ``th``."""
    lim = gd.town_hall_limits[th]
    buildings: list[tuple[str, int]] = []
    for eid, entry in sorted(lim.buildings.items()):
        if eid == "wall" or entry.max_count == 0:
            continue
        for inst in range(1, entry.max_count + 1):
            buildings.append((eid, inst))
    traps: list[tuple[str, int]] = []
    for eid, entry in sorted(lim.traps.items()):
        for inst in range(1, entry.max_count + 1):
            traps.append((eid, inst))
    return buildings, traps, lim.buildings["wall"].max_count


def can_place(grid: list[list[bool]], x: int, y: int, w: int, h: int) -> bool:
    if x < 0 or y < 0 or x + w > GRID_SIZE or y + h > GRID_SIZE:
        return False
    for dy in range(h):
        row = grid[y + dy]
        for dx in range(w):
            if row[x + dx]:
                return False
    return True


def mark_grid(grid: list[list[bool]], x: int, y: int, w: int, h: int, val: bool) -> None:
    for dy in range(h):
        row = grid[y + dy]
        for dx in range(w):
            row[x + dx] = val


def generate_square_layout(
    town_hall_level: int,
    mode: LayoutMode = "war",
    *,
    game_data: GameData | None = None,
) -> Layout:
    """Naive baseline: pack all buildings, traps, and walls tightly in a top-left square."""
    gd = _default_game_data() if game_data is None else game_data
    buildings, traps, max_walls = required_entities(town_hall_level, gd)
    grid = [[False] * GRID_SIZE for _ in range(GRID_SIZE)]
    placements: list[Placement] = []

    all_entities = sorted(
        buildings + traps,
        key=lambda pair: (-entity_footprint(pair[0], gd)[0], pair[0], pair[1]),
    )
    for eid, inst in all_entities:
        w, h = entity_footprint(eid, gd)
        placed = False
        for y in range(GRID_SIZE - h + 1):
            for x in range(GRID_SIZE - w + 1):
                if can_place(grid, x, y, w, h):
                    mark_grid(grid, x, y, w, h, True)
                    placements.append(Placement(eid, inst, x, y))
                    placed = True
                    break
            if placed:
                break
        assert placed, f"Naive square failed to place {eid}#{inst}"

    walls: list[tuple[int, int]] = []
    for y in range(GRID_SIZE - 1, -1, -1):
        for x in range(GRID_SIZE):
            if len(walls) >= max_walls:
                break
            if not grid[y][x]:
                grid[y][x] = True
                walls.append((x, y))
        if len(walls) >= max_walls:
            break

    layout = Layout(
        town_hall_level=town_hall_level,
        mode=mode,
        placements=tuple(placements),
        walls=tuple(walls),
        seed=0,
        notes=f"Naive square baseline for TH{town_hall_level}.",
    )
    validate_layout(layout, gd)
    return layout


def generate_random_layout(
    town_hall_level: int,
    mode: LayoutMode = "war",
    *,
    seed: int = 1,
    game_data: GameData | None = None,
) -> Layout:
    """Random valid baseline layout for benchmark comparison."""
    gd = _default_game_data() if game_data is None else game_data
    rng = random.Random(seed)
    buildings, traps, max_walls = required_entities(town_hall_level, gd)
    grid = [[False] * GRID_SIZE for _ in range(GRID_SIZE)]
    placements: list[Placement] = []

    items = buildings + traps
    rng.shuffle(items)
    items.sort(key=lambda pair: -entity_footprint(pair[0], gd)[0])

    for eid, inst in items:
        w, h = entity_footprint(eid, gd)
        pos: tuple[int, int] | None = None
        for _ in range(200):
            x = rng.randint(0, GRID_SIZE - w)
            y = rng.randint(0, GRID_SIZE - h)
            if can_place(grid, x, y, w, h):
                pos = (x, y)
                break
        if pos is None:
            for y in range(GRID_SIZE - h + 1):
                for x in range(GRID_SIZE - w + 1):
                    if can_place(grid, x, y, w, h):
                        pos = (x, y)
                        break
                if pos is not None:
                    break
        assert pos is not None
        mark_grid(grid, pos[0], pos[1], w, h, True)
        placements.append(Placement(eid, inst, pos[0], pos[1]))

    free_tiles = [(x, y) for y in range(GRID_SIZE) for x in range(GRID_SIZE) if not grid[y][x]]
    rng.shuffle(free_tiles)
    walls = tuple(sorted(free_tiles[:max_walls]))
    layout = Layout(
        town_hall_level=town_hall_level,
        mode=mode,
        placements=tuple(placements),
        walls=walls,
        seed=seed,
        notes=f"Random valid baseline for TH{town_hall_level}.",
    )
    validate_layout(layout, gd)
    return layout
