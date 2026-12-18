"""Ground and air defense DPS coverage heat-map computation from cocdata."""

from functools import lru_cache

from cocdata import GameData, load_game_data
from coclayout.models import GRID_SIZE, CoverageMap, Layout


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _defense_profile(
    entity_id: str,
    level: int,
    th_level: int,
    gd: GameData,
) -> tuple[float, float, float, str, bool] | None:
    """Return ``(dps, min_range, max_range, target_type, is_splash)`` or None."""
    bdef = gd.buildings.get(entity_id)
    if bdef is None:
        return None

    # Weaponized Town Hall (TH12+: Giga Tesla, Giga Inferno, Inferno Artillery).
    if entity_id == "town_hall":
        for weapon in bdef.weapons:
            if weapon.town_hall_level == th_level:
                return (
                    float(weapon.dps),
                    0.0,
                    float(weapon.range_tiles),
                    weapon.target_type,
                    weapon.targets > 1,
                )
        return None

    if bdef.defense is None:
        return None
    lvl_obj = bdef.get_level(level)
    dps = float(lvl_obj.dps or 0.0)
    if dps <= 0.0:
        return None
    d = bdef.defense
    return (dps, float(d.min_range_tiles), float(d.range_tiles), d.target_type, d.splash_damage)


def compute_coverage_map(
    layout: Layout,
    game_data: GameData | None = None,
) -> CoverageMap:
    """Compute per-tile summed ground/air DPS and defense coverage counts on the 44x44 grid."""
    gd = _default_game_data() if game_data is None else game_data
    th_limits = gd.town_hall_limits[layout.town_hall_level]

    g_dps = [[0.0] * GRID_SIZE for _ in range(GRID_SIZE)]
    a_dps = [[0.0] * GRID_SIZE for _ in range(GRID_SIZE)]
    sg_dps = [[0.0] * GRID_SIZE for _ in range(GRID_SIZE)]
    sa_dps = [[0.0] * GRID_SIZE for _ in range(GRID_SIZE)]
    g_cnt = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
    a_cnt = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]

    for p in layout.placements:
        if p.entity_id not in gd.buildings:
            continue
        lvl = p.level if p.level is not None else th_limits.buildings[p.entity_id].max_level
        if lvl <= 0:
            continue
        prof = _defense_profile(p.entity_id, lvl, layout.town_hall_level, gd)
        if prof is None:
            continue
        dps, min_r, max_r, target_type, is_splash = prof
        w, h = gd.buildings[p.entity_id].footprint
        cx = p.x + w * 0.5
        cy = p.y + h * 0.5

        min_r2 = min_r * min_r
        max_r2 = max_r * max_r
        hits_ground = target_type in ("ground", "ground_and_air")
        hits_air = target_type in ("air", "ground_and_air")

        y0 = max(0, int(cy - max_r - 1))
        y1 = min(GRID_SIZE - 1, int(cy + max_r + 1))
        x0 = max(0, int(cx - max_r - 1))
        x1 = min(GRID_SIZE - 1, int(cx + max_r + 1))

        for ty in range(y0, y1 + 1):
            dy = (ty + 0.5) - cy
            dy2 = dy * dy
            row_gd = g_dps[ty]
            row_ad = a_dps[ty]
            row_sgd = sg_dps[ty]
            row_sad = sa_dps[ty]
            row_gc = g_cnt[ty]
            row_ac = a_cnt[ty]
            for tx in range(x0, x1 + 1):
                dx = (tx + 0.5) - cx
                dist2 = dx * dx + dy2
                if min_r2 <= dist2 <= max_r2:
                    if hits_ground:
                        row_gd[tx] += dps
                        row_gc[tx] += 1
                        if is_splash:
                            row_sgd[tx] += dps
                    if hits_air:
                        row_ad[tx] += dps
                        row_ac[tx] += 1
                        if is_splash:
                            row_sad[tx] += dps

    return CoverageMap(
        ground_dps=tuple(tuple(r) for r in g_dps),
        air_dps=tuple(tuple(r) for r in a_dps),
        splash_ground_dps=tuple(tuple(r) for r in sg_dps),
        splash_air_dps=tuple(tuple(r) for r in sa_dps),
        ground_count=tuple(tuple(r) for r in g_cnt),
        air_count=tuple(tuple(r) for r in a_cnt),
    )
