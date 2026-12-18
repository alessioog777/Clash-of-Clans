"""Explainable defensive layout scoring with configurable weights.

Base-building heuristics synthesized from current 2025/2026 community guides:
- Clash of Clans Wiki (Home Village 44x44 map & red-line mechanics):
  https://clashofclans.fandom.com/wiki/Village_Edit_Mode
- Blueprint CoC & ClashOfClansLayouts TH12-TH17 Anti-3-Star War Guides:
  https://www.blueprintcoc.com/ , https://clashofclanslayouts.org/
- ClashBaseLink Farming vs. War Layout Heuristics:
  https://clashbaselink.com/
"""

from functools import lru_cache

from cocdata import GameData, load_game_data
from coclayout._scoring_terms import (
    KEY_DEFENSE_IDS,
    STORAGE_IDS,
    TRASH_IDS,
    clamp100,
    closed_compartments,
    score_anti_3_star,
    score_defense_coverage,
    score_traps,
    wall_layer_depth_grid,
)
from coclayout.coverage import compute_coverage_map
from coclayout.models import (
    DEFAULT_FARM_WEIGHTS,
    DEFAULT_WAR_WEIGHTS,
    GRID_SIZE,
    CoverageMap,
    Layout,
    Placement,
    ScoreBreakdown,
    ScoreWeights,
)
from coclayout.validation import compute_red_line


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _building_metrics(
    p: Placement,
    gd: GameData,
    cov: CoverageMap,
    wall_depth: list[list[int]],
) -> tuple[float, float, float, float]:
    """Return ``(wall_layers, edge_dist, ground_cov_cnt, air_cov_cnt)``."""
    w, h = gd.buildings[p.entity_id].footprint
    tiles = [(p.x + dx, p.y + dy) for dy in range(h) for dx in range(w)]
    layers = min(wall_depth[ty][tx] for tx, ty in tiles)
    cx = p.x + w * 0.5
    cy = p.y + h * 0.5
    edge_dist = min(cx, cy, GRID_SIZE - cx, GRID_SIZE - cy)
    g_cnt = sum(cov.ground_count[ty][tx] for tx, ty in tiles) / len(tiles)
    a_cnt = sum(cov.air_count[ty][tx] for tx, ty in tiles) / len(tiles)
    return float(layers), float(edge_dist), g_cnt, a_cnt


def score_layout(
    layout: Layout,
    *,
    game_data: GameData | None = None,
    weights: ScoreWeights | None = None,
    coverage: CoverageMap | None = None,
) -> ScoreBreakdown:
    """Compute an explainable defensive score breakdown for ``layout``."""
    gd = _default_game_data() if game_data is None else game_data
    w = (
        (DEFAULT_WAR_WEIGHTS if layout.mode == "war" else DEFAULT_FARM_WEIGHTS)
        if weights is None
        else weights
    )
    cov = compute_coverage_map(layout, gd) if coverage is None else coverage
    wall_set = set(layout.walls)
    wall_depth = wall_layer_depth_grid(wall_set)
    compartments, _ = closed_compartments(wall_set)

    buildings = [p for p in layout.placements if p.entity_id in gd.buildings]
    traps = [p for p in layout.placements if p.entity_id in gd.traps]

    # 1. Defense coverage heat map.
    cov_score, cov_metrics, cov_msg = score_defense_coverage(buildings, gd, cov)

    # 2. Town Hall protection.
    th_p = next(p for p in buildings if p.entity_id == "town_hall")
    th_layers, th_edge, th_gc, th_ac = _building_metrics(th_p, gd, cov, wall_depth)
    th_score = clamp100(
        45.0 * min(1.0, th_layers / 2.0)
        + 25.0 * min(1.0, th_edge / 16.0)
        + 18.0 * min(1.0, th_gc / 8.0)
        + 12.0 * min(1.0, th_ac / 6.0)
    )
    th_msg = (
        f"Town Hall {th_score:.1f}/100: {int(th_layers)} wall layer(s), "
        f"edge dist {th_edge:.1f}, covered by {th_gc:.1f} ground / {th_ac:.1f} air defenses."
    )

    # 3. Storage protection (Dark Elixir storage weighted 2x).
    storages = [p for p in buildings if p.entity_id in STORAGE_IDS]
    st_weighted = 0.0
    st_denom = 0.0
    st_layers_sum = 0.0
    for st in storages:
        sl, sedge, sgc, sac = _building_metrics(st, gd, cov, wall_depth)
        wt = 2.0 if st.entity_id == "dark_elixir_storage" else 1.0
        st_item = (
            50.0 * min(1.0, sl / 2.0)
            + 20.0 * min(1.0, sedge / 15.0)
            + 18.0 * min(1.0, sgc / 7.0)
            + 12.0 * min(1.0, sac / 5.0)
        )
        st_weighted += wt * st_item
        st_denom += wt
        st_layers_sum += sl
    st_score = clamp100(st_weighted / max(1.0, st_denom))
    mean_st_layers = st_layers_sum / max(1, len(storages))
    st_msg = (
        f"Storages {st_score:.1f}/100: avg {mean_st_layers:.2f} wall layers "
        f"across {len(storages)} storages."
    )

    # 4. Clan Castle & key defenses protection.
    cores = [p for p in buildings if p.entity_id == "clan_castle" or p.entity_id in KEY_DEFENSE_IDS]
    core_pts = 0.0
    core_w = 0.0
    for cp in cores:
        cl, cedge, cgc, cac = _building_metrics(cp, gd, cov, wall_depth)
        wt = 2.5 if cp.entity_id == "clan_castle" else 1.0
        core_pts += wt * (
            45.0 * min(1.0, cl / 2.0)
            + 20.0 * min(1.0, cedge / 14.0)
            + 20.0 * min(1.0, cgc / 7.0)
            + 15.0 * min(1.0, cac / 5.0)
        )
        core_w += wt
    core_score = clamp100(core_pts / max(1.0, core_w))
    core_msg = f"Core & Clan Castle {core_score:.1f}/100 across {len(cores)} priority structures."

    # 5. Wall structure (closed meaningful compartments, layering, wall utilization).
    bldg_tiles = {
        (p.x + dx, p.y + dy)
        for p in buildings
        for dx in range(gd.buildings[p.entity_id].footprint[0])
        for dy in range(gd.buildings[p.entity_id].footprint[1])
    }
    meaningful_comps = [c for c in compartments if len(c) >= 4 and (c & bldg_tiles)]
    enclosed_tiles = set().union(*compartments) if compartments else set()
    useful_walls = sum(
        1
        for wx, wy in wall_set
        if any(
            (wx + dx, wy + dy) in enclosed_tiles for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        )
    )
    wall_util = useful_walls / max(1, len(wall_set)) if wall_set else 0.0
    max_depth = max((wall_depth[p.y][p.x] for p in buildings), default=0)
    target_comps = 7.0 if layout.town_hall_level <= 9 else 9.0
    wall_score = clamp100(
        45.0 * min(1.0, len(meaningful_comps) / target_comps)
        + 30.0 * min(1.0, max_depth / 2.0)
        + 25.0 * wall_util
    )
    wall_msg = (
        f"Wall structure {wall_score:.1f}/100: {len(meaningful_comps)} closed compartments, "
        f"max {max_depth} layers, {wall_util:.0%} useful walls."
    )

    # 6. Funnelling, no interior spawn gaps, no undefended outer star-givers.
    red_line = compute_red_line(layout, gd)
    interior_holes = sum(1 for tx, ty in enclosed_tiles if not red_line[ty][tx])
    trash = [p for p in buildings if p.entity_id in TRASH_IDS]
    defended_trash = 0
    for tp in trash:
        tw, th_h = gd.buildings[tp.entity_id].footprint
        tcx, tcy = min(GRID_SIZE - 1, tp.x + tw // 2), min(GRID_SIZE - 1, tp.y + th_h // 2)
        if cov.ground_count[tcy][tcx] >= 1 or cov.air_count[tcy][tcx] >= 1:
            defended_trash += 1
    defended_ratio = defended_trash / max(1, len(trash))
    funnel_score = clamp100(100.0 * defended_ratio - min(60.0, interior_holes * 15.0))
    funnel_msg = (
        f"Funnelling & edge {funnel_score:.1f}/100: {defended_trash}/{len(trash)} outer buildings "
        f"covered by defenses, {interior_holes} interior red-line hole(s)."
    )

    # 7. Trap synergy & 8. Anti-3-star meta heuristics.
    trap_score, trap_msg = score_traps(traps, buildings, gd, wall_depth)
    meta_score, meta_msg = score_anti_3_star(buildings, gd, wall_depth)

    raw_scores = {
        "defense_coverage": round(cov_score, 2),
        "town_hall_protection": round(th_score, 2),
        "storage_protection": round(st_score, 2),
        "core_defense_protection": round(core_score, 2),
        "wall_structure": round(wall_score, 2),
        "funnelling_and_edge": round(funnel_score, 2),
        "trap_synergy": round(trap_score, 2),
        "anti_3_star_meta": round(meta_score, 2),
    }
    weight_map = {
        "defense_coverage": w.defense_coverage,
        "town_hall_protection": w.town_hall_protection,
        "storage_protection": w.storage_protection,
        "core_defense_protection": w.core_defense_protection,
        "wall_structure": w.wall_structure,
        "funnelling_and_edge": w.funnelling_and_edge,
        "trap_synergy": w.trap_synergy,
        "anti_3_star_meta": w.anti_3_star_meta,
    }
    terms = {k: round(raw_scores[k] * weight_map[k], 3) for k in raw_scores}
    total = round(sum(terms.values()), 2)

    raw_metrics = {
        **cov_metrics,
        "town_hall_wall_layers": th_layers,
        "town_hall_edge_distance": round(th_edge, 2),
        "mean_storage_wall_layers": round(mean_st_layers, 2),
        "closed_compartments": float(len(meaningful_comps)),
        "max_wall_layers": float(max_depth),
        "useful_wall_ratio": round(wall_util, 3),
        "interior_red_line_holes": float(interior_holes),
        "walls_used": float(len(wall_set)),
    }
    explanations = (cov_msg, th_msg, st_msg, core_msg, wall_msg, funnel_msg, trap_msg, meta_msg)
    return ScoreBreakdown(
        total=total,
        mode=layout.mode,
        terms=terms,
        raw_scores=raw_scores,
        raw_metrics=raw_metrics,
        explanations=explanations,
    )
