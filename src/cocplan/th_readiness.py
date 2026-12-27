"""Town Hall readiness calculator: everything except deco must be maxed before TH upgrade."""

import heapq
from collections.abc import Mapping
from typing import Any

from cocdata import GameData, display_name, load_game_data
from cocplan._account_validation import assert_valid_account_profile
from cocplan.account import AccountProfile
from cocplan.menu_config import DEFAULT_DECO_ONLY_IDS
from cocplan.pricing import DE_TO_GOLD_EQUIV, apply_discount
from cocplan.th_readiness_models import (
    CATEGORY_ORDER,
    CategoryProgress,
    MissingUpgrade,
    Readiness,
    RequiredPlacement,
    format_readiness_de,
    rank_top_blockers,
)

__all__ = [
    "CATEGORY_ORDER",
    "CategoryProgress",
    "MissingUpgrade",
    "Readiness",
    "RequiredPlacement",
    "format_readiness_de",
    "lpt_schedule_makespan",
    "th_readiness",
]

_BUILDING_CAT_DE: dict[str, str] = {
    "defense": "Verteidigung",
    "resource": "Ressourcen",
    "army": "Armee",
}


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


def lpt_schedule_makespan(durations_seconds: list[int], workers: int) -> int:
    """Longest-Processing-Time-first (LPT) list scheduling across ``workers`` parallel builders."""
    if workers < 1:
        raise ValueError(f"workers must be >= 1, got {workers!r}")
    jobs = sorted((d for d in durations_seconds if d > 0), reverse=True)
    if not jobs:
        return 0
    loads = [0] * workers
    heapq.heapify(loads)
    for dur in jobs:
        earliest = heapq.heappop(loads)
        heapq.heappush(loads, earliest + dur)
    return max(loads)


def _sum_range(
    levels: tuple[Any, ...],
    from_lvl: int,
    to_lvl: int,
    *,
    discount_factor: float | None,
    time_attr: str,
    cost_attr: str = "cost",
    res_attr: str = "resource",
) -> tuple[dict[str, int], int, list[int]]:
    costs = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    total_time = 0
    job_durations: list[int] = []
    by_lvl = {lv.level: lv for lv in levels}
    for lvl_num in range(from_lvl + 1, to_lvl + 1):
        lv = by_lvl.get(lvl_num)
        if lv is None:
            continue
        c = apply_discount(int(getattr(lv, cost_attr)), discount_factor)
        res = str(getattr(lv, res_attr))
        if res in costs:
            costs[res] += c
        dur = int(getattr(lv, time_attr))
        total_time += dur
        if dur > 0:
            job_durations.append(dur)
    return costs, total_time, job_durations


def _compute_farm_hours(
    costs: Mapping[str, int],
    wall_cost: int,
    loot_per_hour: Mapping[str, float],
) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for res in ("gold", "elixir", "dark_elixir"):
        rate = float(loot_per_hour.get(res, 0.0))
        needed = costs[res]
        if needed == 0:
            out[res] = 0.0
        elif rate <= 0.0:
            out[res] = None
        else:
            out[res] = round(needed / rate, 2)
    ge_rate = float(loot_per_hour.get("gold", 0.0)) + float(loot_per_hour.get("elixir", 0.0))
    if wall_cost == 0:
        out["walls"] = 0.0
    elif ge_rate <= 0.0:
        out["walls"] = None
    else:
        out["walls"] = round(wall_cost / ge_rate, 2)
    return out


def th_readiness(
    profile: AccountProfile,
    *,
    builders: int | None = None,
    loot_per_hour: Mapping[str, float] | None = None,
    discount_factor: float | None = None,
    game_data: GameData | None = None,
) -> Readiness:
    """Evaluate whether ``profile`` is ready for ``town_hall_level + 1`` (all non-deco max)."""
    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    n_builders = profile.builders.total if builders is None else builders
    if type(n_builders) is not int or n_builders < 1:
        raise ValueError(f"builders must be an int >= 1, got {n_builders!r}")
    if discount_factor is not None and (
        type(discount_factor) not in (int, float) or not (0.0 < float(discount_factor) <= 1.0)
    ):
        raise ValueError(f"discount_factor must be in (0.0, 1.0] or None, got {discount_factor!r}")

    th = profile.town_hall_level
    limits = gd.town_hall_limits[th]
    cat_done = {c: 0 for c in CATEGORY_ORDER}
    cat_total = {c: 0 for c in CATEGORY_ORDER}
    reg_costs = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    wall_cost_total = 0
    builder_jobs: list[int] = []
    total_builder_time = 0
    total_lab_time = 0
    missing_items: list[MissingUpgrade] = []
    required_placements: list[RequiredPlacement] = []

    # 1. Buildings (excluding town_hall, wall, and deco-only structures)
    for bid, lim in sorted(limits.buildings.items()):
        if bid in ("town_hall", "wall") or bid in DEFAULT_DECO_ONLY_IDS or lim.max_count == 0:
            continue
        bdef = gd.buildings[bid]
        cat = _BUILDING_CAT_DE.get(bdef.category, "Verteidigung")
        expected_cnt = (
            min(lim.max_count, profile.builders.total) if bid == "builder_hut" else lim.max_count
        )
        placed = list(profile.buildings.get(bid, ()))
        unplaced = max(0, expected_cnt - len(placed))
        cat_total[cat] += expected_cnt * lim.max_level
        cat_done[cat] += sum(min(lvl, lim.max_level) for lvl in placed)

        if unplaced > 0:
            l1 = bdef.get_level(1)
            l1_cost = apply_discount(l1.cost, discount_factor)
            is_required = l1.cost > 0
            if is_required:
                required_placements.append(
                    RequiredPlacement(
                        entity_id=bid,
                        display_name=_safe_display(bid),
                        missing_count=unplaced,
                        placement_cost=l1_cost,
                        placement_resource=l1.resource,
                        placement_time_seconds=l1.build_time_seconds,
                        max_level=lim.max_level,
                    )
                )
            if l1.cost > 0 or l1.build_time_seconds > 0 or lim.max_level > 1:
                c_one, t_one, jobs_one = _sum_range(
                    bdef.levels,
                    0,
                    lim.max_level,
                    discount_factor=discount_factor,
                    time_attr="build_time_seconds",
                )
                for r in reg_costs:
                    reg_costs[r] += c_one[r] * unplaced
                total_builder_time += t_one * unplaced
                builder_jobs.extend(jobs_one * unplaced)
                missing_items.append(
                    MissingUpgrade(
                        entity_id=bid,
                        display_name=_safe_display(bid),
                        category=cat,
                        count=unplaced,
                        from_level=0,
                        to_level=lim.max_level,
                        remaining_levels=lim.max_level * unplaced,
                        cost_gold=c_one["gold"] * unplaced,
                        cost_elixir=c_one["elixir"] * unplaced,
                        cost_dark_elixir=c_one["dark_elixir"] * unplaced,
                        wall_cost=0,
                        time_seconds=t_one * unplaced,
                        needs_placement=is_required,
                    )
                )

        # Group placed instances below max by current level
        by_lvl: dict[int, int] = {}
        for cur in placed:
            if cur < lim.max_level:
                by_lvl[cur] = by_lvl.get(cur, 0) + 1
        for cur, cnt in sorted(by_lvl.items()):
            c_one, t_one, jobs_one = _sum_range(
                bdef.levels,
                cur,
                lim.max_level,
                discount_factor=discount_factor,
                time_attr="build_time_seconds",
            )
            for r in reg_costs:
                reg_costs[r] += c_one[r] * cnt
            total_builder_time += t_one * cnt
            builder_jobs.extend(jobs_one * cnt)
            missing_items.append(
                MissingUpgrade(
                    entity_id=bid,
                    display_name=_safe_display(bid),
                    category=cat,
                    count=cnt,
                    from_level=cur,
                    to_level=lim.max_level,
                    remaining_levels=(lim.max_level - cur) * cnt,
                    cost_gold=c_one["gold"] * cnt,
                    cost_elixir=c_one["elixir"] * cnt,
                    cost_dark_elixir=c_one["dark_elixir"] * cnt,
                    wall_cost=0,
                    time_seconds=t_one * cnt,
                )
            )

    # 2. Traps
    for tid, lim in sorted(limits.traps.items()):
        if lim.max_count == 0:
            continue
        tdef = gd.traps[tid]
        placed = list(profile.traps.get(tid, ()))
        unplaced = max(0, lim.max_count - len(placed))
        cat_total["Fallen"] += lim.max_count * lim.max_level
        cat_done["Fallen"] += sum(min(lvl, lim.max_level) for lvl in placed)

        by_lvl = {}
        if unplaced > 0:
            by_lvl[0] = unplaced
        for cur in placed:
            if cur < lim.max_level:
                by_lvl[cur] = by_lvl.get(cur, 0) + 1
        for cur, cnt in sorted(by_lvl.items()):
            c_one, t_one, jobs_one = _sum_range(
                tdef.levels,
                cur,
                lim.max_level,
                discount_factor=discount_factor,
                time_attr="build_time_seconds",
            )
            for r in reg_costs:
                reg_costs[r] += c_one[r] * cnt
            total_builder_time += t_one * cnt
            builder_jobs.extend(jobs_one * cnt)
            missing_items.append(
                MissingUpgrade(
                    entity_id=tid,
                    display_name=_safe_display(tid),
                    category="Fallen",
                    count=cnt,
                    from_level=cur,
                    to_level=lim.max_level,
                    remaining_levels=(lim.max_level - cur) * cnt,
                    cost_gold=c_one["gold"] * cnt,
                    cost_elixir=c_one["elixir"] * cnt,
                    cost_dark_elixir=c_one["dark_elixir"] * cnt,
                    wall_cost=0,
                    time_seconds=t_one * cnt,
                )
            )

    # 3. Heroes
    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count == 0:
            continue
        hdef = gd.heroes[hid]
        hstate = profile.heroes.get(hid)
        cur = 0 if hstate is None else hstate.level
        cat_total["Helden"] += lim.max_level
        cat_done["Helden"] += min(cur, lim.max_level)
        if cur < lim.max_level:
            c_one, t_one, jobs_one = _sum_range(
                hdef.levels,
                cur,
                lim.max_level,
                discount_factor=discount_factor,
                time_attr="upgrade_time_seconds",
            )
            for r in reg_costs:
                reg_costs[r] += c_one[r]
            total_builder_time += t_one
            builder_jobs.extend(jobs_one)
            missing_items.append(
                MissingUpgrade(
                    entity_id=hid,
                    display_name=_safe_display(hid),
                    category="Helden",
                    count=1,
                    from_level=cur,
                    to_level=lim.max_level,
                    remaining_levels=lim.max_level - cur,
                    cost_gold=c_one["gold"],
                    cost_elixir=c_one["elixir"],
                    cost_dark_elixir=c_one["dark_elixir"],
                    wall_cost=0,
                    time_seconds=t_one,
                )
            )

    # 4. Walls (costs tracked separately from Gold/Elixir because both are accepted)
    wall_lim = limits.buildings.get("wall")
    if wall_lim is not None and wall_lim.max_count > 0:
        wdef = gd.buildings["wall"]
        cat_total["Mauern"] = wall_lim.max_count * wall_lim.max_level
        placed_walls = sum(profile.walls.values())
        cat_done["Mauern"] = sum(
            min(lvl, wall_lim.max_level) * cnt for lvl, cnt in profile.walls.items()
        )
        wall_groups: dict[int, int] = {
            lvl: cnt for lvl, cnt in profile.walls.items() if cnt > 0 and lvl < wall_lim.max_level
        }
        if placed_walls < wall_lim.max_count:
            wall_groups[0] = wall_lim.max_count - placed_walls
        for cur, cnt in sorted(wall_groups.items()):
            c_one, _, _ = _sum_range(
                wdef.levels,
                cur,
                wall_lim.max_level,
                discount_factor=discount_factor,
                time_attr="build_time_seconds",
            )
            unit_wall_cost = c_one["gold"] + c_one["elixir"]
            w_cost = unit_wall_cost * cnt
            wall_cost_total += w_cost
            missing_items.append(
                MissingUpgrade(
                    entity_id="wall",
                    display_name=_safe_display("wall"),
                    category="Mauern",
                    count=cnt,
                    from_level=cur,
                    to_level=wall_lim.max_level,
                    remaining_levels=(wall_lim.max_level - cur) * cnt,
                    cost_gold=0,
                    cost_elixir=0,
                    cost_dark_elixir=0,
                    wall_cost=w_cost,
                    time_seconds=0,
                )
            )

    # 5. Laboratory (troops, spells, siege machines) — only if present in profile
    lab_scanned = bool(profile.troops or profile.spells or profile.siege_machines)
    lab_lim = limits.buildings.get("laboratory")
    max_lab = 0 if lab_lim is None else lab_lim.max_level
    if lab_scanned and max_lab > 0:
        lab_pools = (
            (profile.troops, gd.troops),
            (profile.spells, gd.spells),
            (profile.siege_machines, gd.siege_machines),
        )
        for prof_map, data_map in lab_pools:
            for uid, cur in sorted(prof_map.items()):
                udef = data_map.get(uid)
                if udef is None or getattr(udef, "is_super", False):
                    continue
                allowed = [lv.level for lv in udef.levels if lv.laboratory_required <= max_lab]
                if not allowed:
                    continue
                u_max = max(allowed)
                cat_total["Labor"] += u_max
                cat_done["Labor"] += min(cur, u_max)
                if cur < u_max:
                    c_one, t_one, _ = _sum_range(
                        udef.levels,
                        cur,
                        u_max,
                        discount_factor=discount_factor,
                        time_attr="research_time_seconds",
                        cost_attr="research_cost",
                        res_attr="research_resource",
                    )
                    for r in reg_costs:
                        reg_costs[r] += c_one[r]
                    total_lab_time += t_one
                    missing_items.append(
                        MissingUpgrade(
                            entity_id=uid,
                            display_name=_safe_display(uid),
                            category="Labor",
                            count=1,
                            from_level=cur,
                            to_level=u_max,
                            remaining_levels=u_max - cur,
                            cost_gold=c_one["gold"],
                            cost_elixir=c_one["elixir"],
                            cost_dark_elixir=c_one["dark_elixir"],
                            wall_cost=0,
                            time_seconds=t_one,
                        )
                    )

    # Build category progress table
    categories: list[CategoryProgress] = []
    for cat in CATEGORY_ORDER:
        if cat == "Labor" and not lab_scanned:
            categories.append(
                CategoryProgress("Labor", 0, 0, None, "nicht im Bauarbeiter-Menü enthalten")
            )
            continue
        tot = cat_total[cat]
        done = cat_done[cat]
        pct = 100.0 if tot == 0 else round(100.0 * done / tot, 1)
        categories.append(CategoryProgress(cat, done, tot, pct))

    # Parallel builder makespan via LPT list scheduling
    wall_clock = lpt_schedule_makespan(builder_jobs, n_builders)
    sched_note = (
        f"Listen-Scheduling (LPT: längste Upgrades zuerst auf den nächsten freien der "
        f"{n_builders} Bauarbeiter); Labor separat mit 1 Slot."
    )

    norm_lph: dict[str, float] | None = None
    farm_hours: dict[str, float | None] | None = None
    max_farm_s = 0.0
    if loot_per_hour is not None:
        norm_lph = {
            r: max(0.0, float(loot_per_hour.get(r, 0.0))) for r in ("gold", "elixir", "dark_elixir")
        }
        farm_hours = _compute_farm_hours(reg_costs, wall_cost_total, norm_lph)
        finite_h = [h for h in farm_hours.values() if h is not None]
        if finite_h:
            max_farm_s = max(finite_h) * 3_600.0

    est_seconds = max(float(wall_clock), float(total_lab_time), max_farm_s)
    est_days = round(est_seconds / 86_400.0, 2)

    # Rank 3 largest blockers by time + cost weight
    next_th = th + 1
    non_wall_missing = [m for m in missing_items if m.category != "Mauern"]
    wall_missing = [m for m in missing_items if m.category == "Mauern"]
    ready = not missing_items and not required_placements
    only_walls = bool(wall_missing) and not non_wall_missing and not required_placements

    top_blockers = () if ready else rank_top_blockers(missing_items, DE_TO_GOLD_EQUIV, limit=3)

    if ready:
        verdict = f"Rathaus {next_th}: bereit"
    elif only_walls:
        verdict = f"Rathaus {next_th}: noch nicht (nur Mauern fehlen)"
    else:
        verdict = f"Rathaus {next_th}: noch nicht"

    return Readiness(
        current_th=th,
        next_th=next_th,
        ready=ready,
        only_walls_remaining=only_walls,
        verdict=verdict,
        top_blockers=tuple(top_blockers),
        required_placements=tuple(required_placements),
        missing_items=tuple(missing_items),
        costs=reg_costs,
        wall_cost=wall_cost_total,
        total_builder_time_seconds=total_builder_time,
        builder_wall_clock_seconds=wall_clock,
        builders_used=n_builders,
        total_lab_time_seconds=total_lab_time,
        scheduling_note=sched_note,
        loot_per_hour=norm_lph,
        farm_hours=farm_hours,
        estimated_days=est_days,
        categories=tuple(categories),
        lab_scanned=lab_scanned,
    )
