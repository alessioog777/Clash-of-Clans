"""Helper scoring terms: 0-1 BFS wall depth, closed compartments, traps, anti-3-star."""

from collections import deque
from math import hypot

from cocdata import GameData
from coclayout.models import GRID_SIZE, CoverageMap, Placement

STORAGE_IDS = frozenset({"gold_storage", "elixir_storage", "dark_elixir_storage"})
KEY_DEFENSE_IDS = frozenset(
    {
        "eagle_artillery",
        "monolith",
        "scattershot",
        "inferno_tower",
        "spell_tower",
        "x_bow",
        "air_defense",
        "multi_archer_tower",
        "ricochet_cannon",
        "multi_gear_tower",
        "firespitter",
        "revenge_tower",
        "super_wizard_tower",
        "firecracker_tower",
        "spiky_tower",
    }
)
CORE_THREAT_IDS = frozenset(
    {
        "town_hall",
        "eagle_artillery",
        "monolith",
        "scattershot",
        "inferno_tower",
        "spell_tower",
        "firespitter",
    }
)
SPLASH_DEFENSE_IDS = frozenset(
    {"wizard_tower", "bomb_tower", "mortar", "scattershot", "firespitter", "super_wizard_tower"}
)
TRASH_IDS = frozenset(
    {
        "gold_mine",
        "elixir_collector",
        "dark_elixir_drill",
        "army_camp",
        "barracks",
        "dark_barracks",
        "laboratory",
        "spell_factory",
        "dark_spell_factory",
        "workshop",
        "hero_hall",
        "blacksmith",
        "pet_house",
        "squad_barracks",
        "helper_hut",
        "bobs_hut",
    }
)


def clamp100(val: float) -> float:
    return max(0.0, min(100.0, val))


def placement_center(p: Placement, gd: GameData) -> tuple[float, float]:
    fp = (
        gd.buildings[p.entity_id].footprint
        if p.entity_id in gd.buildings
        else gd.traps[p.entity_id].footprint
    )
    return (p.x + fp[0] * 0.5, p.y + fp[1] * 0.5)


def wall_layer_depth_grid(walls: set[tuple[int, int]]) -> list[list[int]]:
    """0-1 BFS from outside the 44x44 map: minimum wall tiles crossed to reach (x, y)."""
    inf = 999
    dist = [[inf] * GRID_SIZE for _ in range(GRID_SIZE)]
    dq: deque[tuple[int, int]] = deque()

    for i in range(GRID_SIZE):
        for bx, by in ((i, 0), (i, GRID_SIZE - 1), (0, i), (GRID_SIZE - 1, i)):
            cost = 1 if (bx, by) in walls else 0
            if cost < dist[by][bx]:
                dist[by][bx] = cost
                if cost == 0:
                    dq.appendleft((bx, by))
                else:
                    dq.append((bx, by))

    while dq:
        x, y = dq.popleft()
        cur = dist[y][x]
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < GRID_SIZE and 0 <= ny < GRID_SIZE:
                step = 1 if (nx, ny) in walls else 0
                nc = cur + step
                if nc < dist[ny][nx]:
                    dist[ny][nx] = nc
                    if step == 0:
                        dq.appendleft((nx, ny))
                    else:
                        dq.append((nx, ny))
    return dist


def closed_compartments(
    walls: set[tuple[int, int]],
) -> tuple[list[set[tuple[int, int]]], set[tuple[int, int]]]:
    """Return ``(closed_interior_compartments, exterior_non_wall_tiles)``."""
    outside: set[tuple[int, int]] = set()
    q: deque[tuple[int, int]] = deque()
    for i in range(GRID_SIZE):
        for bx, by in ((i, 0), (i, GRID_SIZE - 1), (0, i), (GRID_SIZE - 1, i)):
            if (bx, by) not in walls and (bx, by) not in outside:
                outside.add((bx, by))
                q.append((bx, by))
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < GRID_SIZE and 0 <= ny < GRID_SIZE:
                if (nx, ny) not in walls and (nx, ny) not in outside:
                    outside.add((nx, ny))
                    q.append((nx, ny))

    visited = set(outside) | walls
    compartments: list[set[tuple[int, int]]] = []
    for y in range(GRID_SIZE):
        for x in range(GRID_SIZE):
            if (x, y) in visited:
                continue
            comp: set[tuple[int, int]] = {(x, y)}
            visited.add((x, y))
            cq: deque[tuple[int, int]] = deque([(x, y)])
            while cq:
                cx, cy = cq.popleft()
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < GRID_SIZE and 0 <= ny < GRID_SIZE and (nx, ny) not in visited:
                        visited.add((nx, ny))
                        comp.add((nx, ny))
                        cq.append((nx, ny))
            compartments.append(comp)
    return compartments, outside


def score_defense_coverage(
    buildings: list[Placement],
    gd: GameData,
    cov: CoverageMap,
) -> tuple[float, dict[str, float], str]:
    g_vals: list[float] = []
    a_vals: list[float] = []
    g_counts: list[float] = []
    a_counts: list[float] = []
    for p in buildings:
        w, h = gd.buildings[p.entity_id].footprint
        cx = min(GRID_SIZE - 1, p.x + w // 2)
        cy = min(GRID_SIZE - 1, p.y + h // 2)
        g_vals.append(cov.ground_dps[cy][cx])
        a_vals.append(cov.air_dps[cy][cx])
        g_counts.append(float(cov.ground_count[cy][cx]))
        a_counts.append(float(cov.air_count[cy][cx]))

    mean_g_cnt = sum(g_counts) / max(1, len(g_counts))
    mean_a_cnt = sum(a_counts) / max(1, len(a_counts))
    covered_frac = sum(
        1 for gc, ac in zip(g_counts, a_counts, strict=True) if gc >= 1 and ac >= 1
    ) / max(1, len(g_counts))
    balance = min(mean_g_cnt, mean_a_cnt) / max(0.1, max(mean_g_cnt, mean_a_cnt))
    score = clamp100(
        40.0 * min(1.0, mean_g_cnt / 7.0)
        + 30.0 * min(1.0, mean_a_cnt / 5.0)
        + 20.0 * covered_frac
        + 10.0 * balance
    )
    metrics = {
        "mean_ground_defenses_in_range": round(mean_g_cnt, 2),
        "mean_air_defenses_in_range": round(mean_a_cnt, 2),
        "mean_ground_dps": round(sum(g_vals) / max(1, len(g_vals)), 1),
        "mean_air_dps": round(sum(a_vals) / max(1, len(a_vals)), 1),
        "dual_covered_building_ratio": round(covered_frac, 3),
    }
    msg = (
        f"Coverage {score:.1f}/100: avg {mean_g_cnt:.1f} ground / {mean_a_cnt:.1f} air defenses "
        f"covering buildings ({covered_frac:.0%} dual-covered)."
    )
    return score, metrics, msg


def score_traps(
    traps: list[Placement],
    buildings: list[Placement],
    gd: GameData,
    wall_depth: list[list[int]],
) -> tuple[float, str]:
    if not traps:
        return 100.0, "No traps unlocked at this TH."

    defenses = [p for p in buildings if gd.buildings[p.entity_id].category == "defense"]
    air_targets = [
        p
        for p in buildings
        if p.entity_id in ("air_defense", "town_hall", "eagle_artillery", "inferno_tower")
    ]
    splash_targets = [
        p for p in buildings if p.entity_id in SPLASH_DEFENSE_IDS or p.entity_id == "town_hall"
    ]
    def_centers = [placement_center(d, gd) for d in defenses]
    air_centers = [placement_center(a, gd) for a in air_targets]
    splash_centers = [placement_center(s, gd) for s in splash_targets]

    total_pts = 0.0
    for tr in traps:
        tcx, tcy = placement_center(tr, gd)
        depth = wall_depth[tr.y][tr.x]
        near_defs = sum(1 for dx, dy in def_centers if hypot(tcx - dx, tcy - dy) <= 4.5)
        if tr.entity_id in ("giant_bomb", "giga_bomb"):
            pts = (0.5 if depth >= 1 else 0.1) + 0.5 * min(1.0, near_defs / 2.0)
        elif tr.entity_id in ("air_bomb", "seeking_air_mine"):
            min_air = min((hypot(tcx - ax, tcy - ay) for ax, ay in air_centers), default=20.0)
            pts = (0.4 if depth >= 1 else 0.1) + 0.6 * max(0.0, 1.0 - max(0.0, min_air - 2.0) / 7.0)
        elif tr.entity_id == "tornado_trap":
            min_sp = min((hypot(tcx - sx, tcy - sy) for sx, sy in splash_centers), default=20.0)
            pts = (0.4 if depth >= 1 else 0.0) + 0.6 * max(0.0, 1.0 - max(0.0, min_sp - 2.0) / 6.0)
        elif tr.entity_id == "spring_trap":
            pts = (0.4 if depth >= 1 else 0.1) + 0.6 * min(1.0, near_defs / 2.0)
        else:
            pts = (0.4 if depth >= 1 else 0.25) + 0.6 * min(1.0, near_defs / 2.0)
        total_pts += pts

    score = clamp100(100.0 * total_pts / len(traps))
    return score, f"Trap synergy {score:.1f}/100 across {len(traps)} traps."


def score_anti_3_star(
    buildings: list[Placement],
    gd: GameData,
    wall_depth: list[list[int]],
) -> tuple[float, str]:
    ads = [placement_center(p, gd) for p in buildings if p.entity_id == "air_defense"]
    ad_score = 100.0
    if len(ads) >= 2:
        min_ad_dist = min(
            hypot(ads[i][0] - ads[j][0], ads[i][1] - ads[j][1])
            for i in range(len(ads))
            for j in range(i + 1, len(ads))
        )
        ad_score = clamp100(100.0 * min(1.0, min_ad_dist / 8.0))

    threats = [placement_center(p, gd) for p in buildings if p.entity_id in CORE_THREAT_IDS]
    threat_score = 100.0
    if len(threats) >= 2:
        dists = [
            hypot(threats[i][0] - threats[j][0], threats[i][1] - threats[j][1])
            for i in range(len(threats))
            for j in range(i + 1, len(threats))
        ]
        good_pairs = sum(1 for d in dists if d >= 5.0) / len(dists)
        threat_score = clamp100(100.0 * good_pairs)

    key_defs = [p for p in buildings if p.entity_id in KEY_DEFENSE_IDS]
    chain_score = 100.0
    if len(key_defs) >= 2:
        non_touching = 0
        for i, p in enumerate(key_defs):
            pw, ph = gd.buildings[p.entity_id].footprint
            touches = False
            for j, q in enumerate(key_defs):
                if i == j:
                    continue
                qw, qh = gd.buildings[q.entity_id].footprint
                gap_x = max(0, max(p.x - (q.x + qw), q.x - (p.x + pw)))
                gap_y = max(0, max(p.y - (q.y + qh), q.y - (p.y + ph)))
                if max(gap_x, gap_y) == 0:
                    touches = True
                    break
            if not touches:
                non_touching += 1
        chain_score = clamp100(100.0 * non_touching / len(key_defs))

    splashes = [placement_center(p, gd) for p in buildings if p.entity_id in SPLASH_DEFENSE_IDS]
    quads = {(x >= GRID_SIZE / 2, y >= GRID_SIZE / 2) for x, y in splashes}
    splash_score = clamp100(100.0 * len(quads) / min(4, max(1, len(splashes))))

    interior_keys = (
        sum(1 for p in key_defs if wall_depth[p.y][p.x] >= 1) / max(1, len(key_defs))
        if key_defs
        else 1.0
    )
    score = clamp100(
        0.28 * ad_score
        + 0.27 * threat_score
        + 0.20 * chain_score
        + 0.15 * splash_score
        + 10.0 * interior_keys
    )
    return (
        score,
        f"Anti-3-star {score:.1f}/100 (AD spread {ad_score:.0f}, "
        f"threat isolation {threat_score:.0f}, anti-chain {chain_score:.0f}, "
        f"splash quads {len(quads)}/4).",
    )
