"""Deterministic multi-compartment base generator + simulated annealing optimizer."""

import math
import random
from functools import lru_cache

from cocdata import GameData, load_game_data
from coclayout._scoring_terms import KEY_DEFENSE_IDS, STORAGE_IDS
from coclayout.baselines import (
    can_place,
    generate_random_layout,
    generate_square_layout,
    mark_grid,
    required_entities,
)
from coclayout.models import GRID_SIZE, Layout, LayoutMode, Placement, ScoreWeights
from coclayout.scoring import score_layout
from coclayout.validation import entity_footprint, validate_layout

__all__ = ["generate_layout", "generate_random_layout", "generate_square_layout"]


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _build_compartment_walls(
    max_walls: int,
) -> tuple[set[tuple[int, int]], list[tuple[int, int, int, int]]]:
    """Construct a closed 3x3 compartment grid (9-13 closed compartments, 2 layers to core)."""
    max_span_by_walls = (max_walls + 8) // 8
    span = min(30, max(22, max_span_by_walls))
    x0 = (GRID_SIZE - (span + 1)) // 2
    x3 = x0 + span
    core_w = 10 if span >= 28 else (9 if span >= 25 else 8)
    side_w = (span - core_w) // 2
    x1 = x0 + side_w
    x2 = x3 - side_w
    xs = (x0, x1, x2, x3)
    ys = (x0, x1, x2, x3)

    walls: set[tuple[int, int]] = set()
    for y in ys:
        for x in range(x0, x3 + 1):
            walls.add((x, y))
    for x in xs:
        for y in range(x0, x3 + 1):
            walls.add((x, y))

    extra_segments: list[list[tuple[int, int]]] = [
        [((x1 + x2) // 2, y) for y in range(x0 + 1, x1)],
        [((x1 + x2) // 2, y) for y in range(x2 + 1, x3)],
        [(x, (x1 + x2) // 2) for x in range(x0 + 1, x1)],
        [(x, (x1 + x2) // 2) for x in range(x2 + 1, x3)],
    ]
    used_splits: list[bool] = []
    for seg in extra_segments:
        new_tiles = [t for t in seg if t not in walls]
        if len(walls) + len(new_tiles) <= max_walls and len(new_tiles) >= 6:
            walls.update(new_tiles)
            used_splits.append(True)
        else:
            used_splits.append(False)

    boxes: list[tuple[int, int, int, int]] = [(x1 + 1, x1 + 1, x2 - 1, x2 - 1)]
    mid = (x1 + x2) // 2
    if used_splits[0]:
        boxes.extend([(x1 + 1, x0 + 1, mid - 1, x1 - 1), (mid + 1, x0 + 1, x2 - 1, x1 - 1)])
    else:
        boxes.append((x1 + 1, x0 + 1, x2 - 1, x1 - 1))
    if used_splits[1]:
        boxes.extend([(x1 + 1, x2 + 1, mid - 1, x3 - 1), (mid + 1, x2 + 1, x2 - 1, x3 - 1)])
    else:
        boxes.append((x1 + 1, x2 + 1, x2 - 1, x3 - 1))
    if used_splits[2]:
        boxes.extend([(x0 + 1, x1 + 1, x1 - 1, mid - 1), (x0 + 1, mid + 1, x1 - 1, x2 - 1)])
    else:
        boxes.append((x0 + 1, x1 + 1, x1 - 1, x2 - 1))
    if used_splits[3]:
        boxes.extend([(x2 + 1, x1 + 1, x3 - 1, mid - 1), (x2 + 1, mid + 1, x3 - 1, x2 - 1)])
    else:
        boxes.append((x2 + 1, x1 + 1, x3 - 1, x2 - 1))
    boxes.extend(
        [
            (x0 + 1, x0 + 1, x1 - 1, x1 - 1),
            (x2 + 1, x0 + 1, x3 - 1, x1 - 1),
            (x0 + 1, x2 + 1, x1 - 1, x3 - 1),
            (x2 + 1, x2 + 1, x3 - 1, x3 - 1),
        ]
    )
    return walls, boxes


def _building_priority(eid: str, mode: LayoutMode, gd: GameData) -> tuple[int, int, str]:
    if mode == "war":
        if eid == "town_hall":
            return (0, 0, eid)
        if eid == "clan_castle":
            return (0, 1, eid)
        if eid in ("monolith", "eagle_artillery", "spell_tower", "inferno_tower", "scattershot"):
            return (1, 0, eid)
        if eid in KEY_DEFENSE_IDS:
            return (2, 0, eid)
        if eid in STORAGE_IDS:
            return (3, 0, eid)
        if gd.buildings[eid].category == "defense":
            return (4, 0, eid)
        return (5, 0, eid)
    if eid == "dark_elixir_storage":
        return (0, 0, eid)
    if eid in STORAGE_IDS:
        return (0, 1, eid)
    if eid == "clan_castle":
        return (0, 2, eid)
    if eid in ("monolith", "eagle_artillery", "inferno_tower", "scattershot", "spell_tower"):
        return (1, 0, eid)
    if eid in KEY_DEFENSE_IDS:
        return (2, 0, eid)
    if eid == "town_hall":
        return (3, 0, eid)
    if gd.buildings[eid].category == "defense":
        return (3, 1, eid)
    return (5, 0, eid)


def _find_spot_in_box(
    grid: list[list[bool]],
    box: tuple[int, int, int, int],
    w: int,
    h: int,
    target_cx: float,
    target_cy: float,
    prefer_gap: bool = False,
) -> tuple[int, int] | None:
    x0, y0, x1, y1 = box
    best: tuple[float, int, int] | None = None
    for y in range(y0, y1 - h + 2):
        for x in range(x0, x1 - w + 2):
            if not can_place(grid, x, y, w, h):
                continue
            cx, cy = x + w * 0.5, y + h * 0.5
            dist = abs(cx - target_cx) + abs(cy - target_cy)
            if prefer_gap:
                adj_occ = 0
                for gy in range(max(0, y - 1), min(GRID_SIZE, y + h + 1)):
                    for gx in range(max(0, x - 1), min(GRID_SIZE, x + w + 1)):
                        if not (x <= gx < x + w and y <= gy < y + h) and grid[gy][gx]:
                            adj_occ += 1
                dist += 0.15 * adj_occ
            cand = (dist, y, x)
            if best is None or cand < best:
                best = cand
    return None if best is None else (best[2], best[1])


def _find_nearest_outer_spot(
    grid: list[list[bool]],
    w: int,
    h: int,
    rng: random.Random,
    *,
    quadrant_hint: int | None = None,
) -> tuple[int, int] | None:
    center = GRID_SIZE * 0.5
    best: tuple[float, int, int] | None = None
    for y in range(GRID_SIZE - h + 1):
        for x in range(GRID_SIZE - w + 1):
            if not can_place(grid, x, y, w, h):
                continue
            cx, cy = x + w * 0.5, y + h * 0.5
            dist = math.hypot(cx - center, cy - center)
            if quadrant_hint is not None:
                q = (0 if cx < center else 1) + (0 if cy < center else 2)
                if q != quadrant_hint:
                    dist += 3.0
            cand = (dist + rng.uniform(0.0, 0.05), y, x)
            if best is None or cand < best:
                best = cand
    return None if best is None else (best[2], best[1])


def _build_initial_layout(
    th: int,
    mode: LayoutMode,
    gd: GameData,
    rng: random.Random,
) -> tuple[Layout, list[list[bool]]]:
    buildings, traps, max_walls = required_entities(th, gd)
    walls, boxes = _build_compartment_walls(max_walls)
    grid = [[False] * GRID_SIZE for _ in range(GRID_SIZE)]
    for wx, wy in walls:
        grid[wy][wx] = True

    buildings.sort(key=lambda pair: (_building_priority(pair[0], mode, gd), pair[1]))
    placements: list[Placement] = []
    type_counter: dict[str, int] = {}
    wing_boxes = boxes[1:]
    center = GRID_SIZE * 0.5

    for eid, inst in buildings:
        w, h = entity_footprint(eid, gd)
        prio_tier = _building_priority(eid, mode, gd)[0]
        idx_of_type = type_counter.get(eid, 0)
        type_counter[eid] = idx_of_type + 1
        pos: tuple[int, int] | None = None
        is_key = eid in KEY_DEFENSE_IDS

        if prio_tier <= 1:
            if idx_of_type == 0 or eid in ("town_hall", "clan_castle", "dark_elixir_storage"):
                pos = _find_spot_in_box(grid, boxes[0], w, h, center, center, prefer_gap=is_key)
            if pos is None and wing_boxes:
                start = idx_of_type % len(wing_boxes)
                for offset in range(len(wing_boxes)):
                    box = wing_boxes[(start + offset) % len(wing_boxes)]
                    bcx, bcy = (box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5
                    pos = _find_spot_in_box(grid, box, w, h, bcx, bcy, prefer_gap=is_key)
                    if pos is not None:
                        break
        elif prio_tier <= 4:
            ordered = [
                wing_boxes[(idx_of_type + k) % len(wing_boxes)] for k in range(len(wing_boxes))
            ] + [boxes[0]]
            for box in ordered:
                bcx, bcy = (box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5
                pos = _find_spot_in_box(grid, box, w, h, bcx, bcy, prefer_gap=is_key)
                if pos is not None:
                    break

        if pos is None:
            pos = _find_nearest_outer_spot(grid, w, h, rng, quadrant_hint=(idx_of_type % 4))
        if pos is None:
            pos = _find_nearest_outer_spot(grid, w, h, rng)
        assert pos is not None, f"Failed to place {eid}#{inst} at TH{th}"
        mark_grid(grid, pos[0], pos[1], w, h, True)
        placements.append(Placement(eid, inst, pos[0], pos[1]))

    # Place 2x2 traps before 1x1 traps so interior 2x2 pockets stay intact.
    traps.sort(key=lambda pair: (-entity_footprint(pair[0], gd)[0], pair[0], pair[1]))
    for eid, inst in traps:
        w, h = entity_footprint(eid, gd)
        pos = None
        for box in boxes:
            bcx, bcy = (box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5
            pos = _find_spot_in_box(grid, box, w, h, bcx, bcy)
            if pos is not None:
                break
        if pos is None:
            pos = _find_nearest_outer_spot(grid, w, h, rng)
        assert pos is not None, f"Failed to place trap {eid}#{inst} at TH{th}"
        mark_grid(grid, pos[0], pos[1], w, h, True)
        placements.append(Placement(eid, inst, pos[0], pos[1]))

    layout = Layout(
        town_hall_level=th,
        mode=mode,
        placements=tuple(placements),
        walls=tuple(sorted(walls)),
        seed=0,
        notes=f"Generated {mode} multi-compartment layout for TH{th}.",
    )
    return layout, grid


def generate_layout(
    town_hall_level: int,
    mode: LayoutMode,
    *,
    seed: int = 42,
    iterations: int = 180,
    game_data: GameData | None = None,
    weights: ScoreWeights | None = None,
) -> Layout:
    """Generate a validated, optimized Home Village layout using multi-compartment SA search."""
    gd = _default_game_data() if game_data is None else game_data
    rng = random.Random(seed)
    cur_layout, grid = _build_initial_layout(town_hall_level, mode, gd, rng)
    cur_placements = list(cur_layout.placements)
    cur_score = score_layout(cur_layout, game_data=gd, weights=weights).total
    best_placements = list(cur_placements)
    best_score = cur_score

    bldg_by_fp: dict[tuple[int, int], list[int]] = {}
    trap_indices: list[int] = []
    for idx, p in enumerate(cur_placements):
        if p.entity_id in gd.traps:
            trap_indices.append(idx)
        else:
            fp = gd.buildings[p.entity_id].footprint
            bldg_by_fp.setdefault(fp, []).append(idx)
    swappable_fps = [fp for fp, idxs in bldg_by_fp.items() if len(idxs) >= 2]

    for step in range(max(0, iterations)):
        temp = max(0.05, 1.5 * (1.0 - step / max(1, iterations)))
        move_type = "trap" if (trap_indices and rng.random() < 0.35) else "swap"

        if move_type == "swap" and swappable_fps:
            fp = rng.choice(swappable_fps)
            i, j = rng.sample(bldg_by_fp[fp], 2)
            pi, pj = cur_placements[i], cur_placements[j]
            if pi.entity_id == pj.entity_id:
                continue
            cur_placements[i] = Placement(pi.entity_id, pi.instance, pj.x, pj.y, pi.level)
            cur_placements[j] = Placement(pj.entity_id, pj.instance, pi.x, pi.y, pj.level)
            cand = Layout(town_hall_level, mode, tuple(cur_placements), cur_layout.walls, seed, "")
            cand_score = score_layout(cand, game_data=gd, weights=weights).total
            delta = cand_score - cur_score
            if delta >= 0.0 or rng.random() < math.exp(delta / temp):
                cur_score = cand_score
                if cand_score > best_score:
                    best_score = cand_score
                    best_placements = list(cur_placements)
            else:
                cur_placements[i], cur_placements[j] = pi, pj
        elif trap_indices:
            ti = rng.choice(trap_indices)
            tp = cur_placements[ti]
            tw, th_h = gd.traps[tp.entity_id].footprint
            mark_grid(grid, tp.x, tp.y, tw, th_h, False)
            new_pos: tuple[int, int] | None = None
            for _ in range(15):
                nx = rng.randint(5, GRID_SIZE - 5 - tw)
                ny = rng.randint(5, GRID_SIZE - 5 - th_h)
                if can_place(grid, nx, ny, tw, th_h):
                    new_pos = (nx, ny)
                    break
            if new_pos is None:
                mark_grid(grid, tp.x, tp.y, tw, th_h, True)
                continue
            mark_grid(grid, new_pos[0], new_pos[1], tw, th_h, True)
            cur_placements[ti] = Placement(
                tp.entity_id, tp.instance, new_pos[0], new_pos[1], tp.level
            )
            cand = Layout(town_hall_level, mode, tuple(cur_placements), cur_layout.walls, seed, "")
            cand_score = score_layout(cand, game_data=gd, weights=weights).total
            delta = cand_score - cur_score
            if delta >= 0.0 or rng.random() < math.exp(delta / temp):
                cur_score = cand_score
                if cand_score > best_score:
                    best_score = cand_score
                    best_placements = list(cur_placements)
            else:
                mark_grid(grid, new_pos[0], new_pos[1], tw, th_h, False)
                mark_grid(grid, tp.x, tp.y, tw, th_h, True)
                cur_placements[ti] = tp

    final = Layout(
        town_hall_level=town_hall_level,
        mode=mode,
        placements=tuple(best_placements),
        walls=cur_layout.walls,
        seed=seed,
        notes=(
            f"SA-optimized {mode} layout (TH{town_hall_level}, seed={seed}, "
            f"score={best_score:.2f})."
        ),
    )
    validate_layout(final, gd)
    return final
