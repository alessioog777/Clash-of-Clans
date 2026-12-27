"""Deterministic attack planner ranking candidate plans via battle simulation."""

from functools import lru_cache
from math import hypot

from cocdata import GameData, load_game_data
from coclayout import GRID_SIZE, compute_red_line
from cocplan.army_models import ArmyChoice
from cocplan.attack_models import (
    AIR_UNITS,
    RESOURCE_BUILDING_IDS,
    SIDES,
    VALID_ATTACK_MODES,
    AttackMode,
    AttackPlan,
    AttackStep,
    EnemyBase,
    RankedAttackPlan,
    SimulationResult,
    deploy_points_for_side,
    is_outside_red_line,
    nearest_legal_deploy,
)
from cocplan.attack_sim import simulate_attack

__all__ = ["is_outside_red_line", "plan_attack"]


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _detect_archetype(army: ArmyChoice) -> str:
    comp = army.composition
    if "sneaky_goblin" in comp or "goblin" in comp:
        return "sneaky_snipe"
    if "healer" in comp and ("miner" in comp or "hog_rider" in comp or "balloon" in comp):
        return "queen_charge_hybrid"
    if any(
        t in comp
        for t in ("root_rider", "electro_titan", "super_yeti", "super_bowler", "super_witch")
    ):
        return "heavy_smash"
    air_units = sum(cnt for tid, cnt in comp.items() if tid in AIR_UNITS)
    if air_units >= sum(comp.values()) * 0.5:
        return "air_assault"
    return "ground_push"


def _building_centers(enemy: EnemyBase, gd: GameData) -> list[tuple[str, float, float]]:
    out: list[tuple[str, float, float]] = []
    for p in enemy.layout.placements:
        if p.entity_id not in gd.buildings:
            continue
        w, h = gd.buildings[p.entity_id].footprint
        out.append((p.entity_id, p.x + w * 0.5, p.y + h * 0.5))
    return out


def _contact_point_from_side(
    side: str,
    centers: list[tuple[str, float, float]],
    target_ids: frozenset[str],
) -> tuple[int, int]:
    """Predict the primary spell contact point when entering from ``side``."""
    anchor = {
        "north": (22.0, 4.0),
        "south": (22.0, 40.0),
        "west": (4.0, 22.0),
        "east": (40.0, 22.0),
    }[side]
    pool = [c for c in centers if c[0] in target_ids] or centers
    nearest = min(pool, key=lambda c: (hypot(c[1] - anchor[0], c[2] - anchor[1]), c[0]))
    return (
        max(0, min(GRID_SIZE - 1, int(nearest[1]))),
        max(0, min(GRID_SIZE - 1, int(nearest[2]))),
    )


def _build_farm_steps_for_side(
    side: str,
    army: ArmyChoice,
    enemy: EnemyBase,
    red_line: list[list[bool]],
    gd: GameData,
    *,
    multi_side: bool = False,
) -> list[AttackStep]:
    pts = deploy_points_for_side(side, red_line, count=5)
    centers = _building_centers(enemy, gd)
    steps: list[AttackStep] = []

    if multi_side:
        # Target top resource clusters around the outer perimeter using minimal split squads.
        res_bldgs = [c for c in centers if c[0] in RESOURCE_BUILDING_IDS]
        res_bldgs.sort(key=lambda c: (min(c[1], c[2], GRID_SIZE - c[1], GRID_SIZE - c[2]), c[0]))
        top_targets = res_bldgs[:4] or centers[:2]
        deploy_pts = [nearest_legal_deploy((c[1], c[2]), red_line) for c in top_targets]
    else:
        deploy_pts = pts

    # Split troops into funnel/snipers + main loot wave.
    troop_items = sorted(army.composition.items(), key=lambda kv: (-kv[1], kv[0]))
    t_cur = 0.0
    for idx, (tid, cnt) in enumerate(troop_items):
        if tid in ("wall_breaker", "super_wall_breaker"):
            pt = deploy_pts[len(deploy_pts) // 2]
            steps.append(
                AttackStep(2.0, tid, "troop", cnt, pt, "Open outer walls toward storages.")
            )
            continue
        if idx == 0 and cnt >= 4:
            # Funnel / edge collectors first, then main loot push.
            funnel_n = max(2, cnt // 4)
            main_n = cnt - funnel_n
            steps.append(
                AttackStep(
                    t_cur,
                    tid,
                    "troop",
                    funnel_n // 2,
                    deploy_pts[0],
                    f"Funnel left flank ({side}) to clear outer collectors.",
                )
            )
            steps.append(
                AttackStep(
                    t_cur + 1.0,
                    tid,
                    "troop",
                    funnel_n - funnel_n // 2,
                    deploy_pts[-1],
                    f"Funnel right flank ({side}) to steer troops into storages.",
                )
            )
            steps.append(
                AttackStep(
                    t_cur + 4.0,
                    tid,
                    "troop",
                    main_n,
                    deploy_pts[len(deploy_pts) // 2],
                    f"Main farming wave ({side}) into resource storages.",
                )
            )
            t_cur += 5.0
        else:
            pt = deploy_pts[idx % len(deploy_pts)]
            steps.append(
                AttackStep(t_cur + 2.0, tid, "troop", cnt, pt, f"Support farming troops ({side}).")
            )

    if army.siege is not None:
        steps.append(
            AttackStep(
                6.0,
                army.siege,
                "siege",
                1,
                deploy_pts[len(deploy_pts) // 2],
                "Siege entry toward storages / Town Hall.",
            )
        )
    for h_idx, hid in enumerate(army.heroes):
        steps.append(
            AttackStep(
                7.0 + h_idx * 1.0,
                hid,
                "hero",
                1,
                deploy_pts[len(deploy_pts) // 2],
                f"Hero {hid} supports storage push ({side}).",
            )
        )

    # Spells dropped on predicted resource/defense contact points.
    contact = _contact_point_from_side(side, centers, RESOURCE_BUILDING_IDS)
    th_contact = _contact_point_from_side(side, centers, frozenset({"town_hall"}))
    for s_idx, (sid, cnt) in enumerate(sorted(army.spells.items())):
        if sid in ("lightning_spell", "earthquake_spell"):
            ad_pt = _contact_point_from_side(
                side, centers, frozenset({"air_defense", "inferno_tower"})
            )
            steps.append(
                AttackStep(0.0, sid, "spell", cnt, ad_pt, f"Opening {sid} on key defense.")
            )
        elif sid == "jump_spell":
            steps.append(
                AttackStep(4.0, sid, "spell", cnt, contact, "Bridge wall compartment to storages.")
            )
        else:
            tgt = th_contact if s_idx % 2 == 1 else contact
            steps.append(
                AttackStep(9.0 + s_idx * 3.0, sid, "spell", cnt, tgt, f"Support {sid} at contact.")
            )

    steps.sort(key=lambda s: (s.time_offset_seconds, s.unit))
    return steps


def _build_war_steps_for_side(
    side: str,
    archetype: str,
    army: ArmyChoice,
    enemy: EnemyBase,
    red_line: list[list[bool]],
    gd: GameData,
) -> list[AttackStep]:
    pts = deploy_points_for_side(side, red_line, count=5)
    left_pt, mid_left, center_pt, mid_right, right_pt = pts
    centers = _building_centers(enemy, gd)
    steps: list[AttackStep] = []

    # Phase 1: Opening spells (Zap/Quake on Air Defenses / Infernos).
    ad_pt = _contact_point_from_side(side, centers, frozenset({"air_defense", "inferno_tower"}))
    core_pt = _contact_point_from_side(
        side, centers, frozenset({"town_hall", "eagle_artillery", "monolith", "scattershot"})
    )
    for sid, cnt in sorted(army.spells.items()):
        if sid in ("lightning_spell", "earthquake_spell"):
            steps.append(
                AttackStep(0.0, sid, "spell", cnt, ad_pt, f"Opening {sid} on air/core defense.")
            )

    # Phase 2: Funnel & Queen Charge / flank clearing.
    deployed_troops: set[str] = set()
    deployed_heroes: set[str] = set()
    if archetype == "queen_charge_hybrid" and "archer_queen" in army.heroes:
        steps.append(
            AttackStep(1.0, "archer_queen", "hero", 1, left_pt, "Start Queen Charge flank.")
        )
        deployed_heroes.add("archer_queen")
        if "healer" in army.composition:
            steps.append(
                AttackStep(
                    2.0,
                    "healer",
                    "troop",
                    army.composition["healer"],
                    left_pt,
                    "Pair Healers with Queen.",
                )
            )
            deployed_troops.add("healer")
    for funnel_id in ("baby_dragon", "wizard", "minion", "archer"):
        if funnel_id in army.composition and funnel_id not in deployed_troops:
            cnt = army.composition[funnel_id]
            steps.append(
                AttackStep(
                    2.0, funnel_id, "troop", max(1, cnt // 2), left_pt, f"Left funnel ({side})."
                )
            )
            if cnt > 1:
                steps.append(
                    AttackStep(
                        3.0,
                        funnel_id,
                        "troop",
                        cnt - max(1, cnt // 2),
                        right_pt,
                        f"Right funnel ({side}).",
                    )
                )
            deployed_troops.add(funnel_id)
            break

    # Phase 3: Wall openers & Siege Machine core entry.
    for wb_id in ("super_wall_breaker", "wall_breaker"):
        if wb_id in army.composition and wb_id not in deployed_troops:
            steps.append(
                AttackStep(
                    5.0,
                    wb_id,
                    "troop",
                    army.composition[wb_id],
                    center_pt,
                    "Open core entry compartment.",
                )
            )
            deployed_troops.add(wb_id)
    if army.siege is not None:
        steps.append(
            AttackStep(7.0, army.siege, "siege", 1, center_pt, f"Siege core entry from {side}.")
        )

    # Phase 4: Main army wave spread across the funneled entry line.
    t_wave = 8.0
    for tid, cnt in sorted(army.composition.items(), key=lambda kv: (-kv[1], kv[0])):
        if tid in deployed_troops:
            continue
        if cnt >= 4:
            half = cnt // 2
            steps.append(
                AttackStep(
                    t_wave, tid, "troop", half, mid_left, f"Main {archetype} wave left-center."
                )
            )
            steps.append(
                AttackStep(
                    t_wave + 1.5,
                    tid,
                    "troop",
                    cnt - half,
                    mid_right,
                    f"Main {archetype} wave right-center.",
                )
            )
        else:
            steps.append(
                AttackStep(t_wave, tid, "troop", cnt, center_pt, f"Main {archetype} wave center.")
            )
        t_wave += 2.0

    # Phase 5: Remaining heroes behind main push.
    for h_idx, hid in enumerate(army.heroes):
        if hid in deployed_heroes:
            continue
        steps.append(
            AttackStep(
                10.0 + h_idx * 1.5, hid, "hero", 1, center_pt, f"Hero {hid} reinforces core push."
            )
        )

    # Phase 6: Timed support spells on predicted core contact points.
    t_sp = 14.0
    for sid, cnt in sorted(army.spells.items()):
        if sid in ("lightning_spell", "earthquake_spell"):
            continue
        steps.append(
            AttackStep(
                t_sp, sid, "spell", cnt, core_pt, f"Core support {sid} over high-DPS defenses."
            )
        )
        t_sp += 5.0

    steps.sort(key=lambda s: (s.time_offset_seconds, s.unit))
    return steps


def _rank_sim_result(sim: SimulationResult, mode: AttackMode, th_outside: bool) -> float:
    if mode == "farm":
        loot_score = sim.loot_taken.weighted_total / 10_000.0
        th_bonus = (
            25.0
            if (th_outside and sim.town_hall_destroyed)
            else (10.0 if sim.town_hall_destroyed else 0.0)
        )
        return round(loot_score + 0.5 * sim.destruction_percent + th_bonus, 3)
    # War (3-star aim): stars dominate, then destruction %, then TH kill & survivors.
    return round(
        sim.stars * 100.0
        + sim.destruction_percent
        + (20.0 if sim.town_hall_destroyed else 0.0)
        + 0.2 * sim.surviving_units,
        3,
    )


def plan_attack(
    army: ArmyChoice,
    enemy: EnemyBase,
    mode: AttackMode,
    *,
    game_data: GameData | None = None,
) -> AttackPlan:
    """Generate, simulate, and rank 4-5 candidate attack plans, returning the strongest."""
    if not isinstance(army, ArmyChoice):
        raise ValueError(f"army must be an ArmyChoice, got {type(army).__name__}")
    if not isinstance(enemy, EnemyBase):
        raise ValueError(f"enemy must be an EnemyBase, got {type(enemy).__name__}")
    if mode not in VALID_ATTACK_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")

    gd = _default_game_data() if game_data is None else game_data
    red_line = compute_red_line(enemy.layout, gd)
    archetype = _detect_archetype(army)
    th_outside = enemy.is_town_hall_outside_walls()

    evaluated: list[tuple[float, str, str, list[AttackStep], SimulationResult]] = []
    for side in SIDES:
        if mode == "farm":
            steps = _build_farm_steps_for_side(side, army, enemy, red_line, gd, multi_side=False)
        else:
            steps = _build_war_steps_for_side(side, archetype, army, enemy, red_line, gd)
        sim = simulate_attack(steps, enemy, game_data=gd)
        score = _rank_sim_result(sim, mode, th_outside)
        evaluated.append((score, f"{mode}_{archetype}_{side}", side, steps, sim))

    # 5th candidate: multi-side perimeter snipe (farm) or TH-closest blitz (war).
    if mode == "farm":
        steps5 = _build_farm_steps_for_side("north", army, enemy, red_line, gd, multi_side=True)
        sim5 = simulate_attack(steps5, enemy, game_data=gd)
        evaluated.append(
            (
                _rank_sim_result(sim5, mode, th_outside),
                f"farm_{archetype}_multi_side",
                "multi_side",
                steps5,
                sim5,
            )
        )
    else:
        th_p = next((p for p in enemy.layout.placements if p.entity_id == "town_hall"), None)
        th_side = "north"
        if th_p is not None:
            dists = {
                "north": th_p.y,
                "south": GRID_SIZE - th_p.y,
                "west": th_p.x,
                "east": GRID_SIZE - th_p.x,
            }
            th_side = min(dists, key=lambda s: (dists[s], s))
        steps5 = _build_war_steps_for_side(th_side, archetype, army, enemy, red_line, gd)
        # Shift main push slightly earlier for a fast Town Hall core blitz.
        blitz_steps = [
            AttackStep(
                max(0.0, s.time_offset_seconds - 1.5),
                s.unit,
                s.unit_kind,
                s.count,
                s.tile,
                f"[Blitz] {s.reason}",
            )
            if s.unit_kind in ("troop", "hero", "siege") and s.time_offset_seconds >= 5.0
            else s
            for s in steps5
        ]
        blitz_steps.sort(key=lambda s: (s.time_offset_seconds, s.unit))
        sim5 = simulate_attack(blitz_steps, enemy, game_data=gd)
        evaluated.append(
            (
                _rank_sim_result(sim5, mode, th_outside),
                f"war_{archetype}_th_blitz_{th_side}",
                f"blitz_{th_side}",
                blitz_steps,
                sim5,
            )
        )

    evaluated.sort(key=lambda item: (-item[0], item[1]))
    best_score, _, best_side, best_steps, best_sim = evaluated[0]

    # Safety check: verify zero troop/hero/siege steps deploy inside the red line.
    for st in best_steps:
        if st.unit_kind != "spell":
            assert is_outside_red_line(st.tile, red_line), f"Illegal red-line deploy at {st.tile}"

    candidates = tuple(
        RankedAttackPlan(pid, side, archetype, sc, sim) for sc, pid, side, _, sim in evaluated
    )
    reason = (
        f"Best {mode} plan ({archetype}, entry={best_side}): simulated "
        f"{best_sim.stars} star(s), {best_sim.destruction_percent:.1f}% destruction, "
        f"loot {best_sim.loot_taken.gold:,}G / {best_sim.loot_taken.elixir:,}E / "
        f"{best_sim.loot_taken.dark_elixir:,}DE (ranked #1 of {len(candidates)} candidates)."
    )
    return AttackPlan(
        mode=mode,
        army_id=army.army_id,
        archetype=archetype,
        entry_side=best_side,
        steps=tuple(best_steps),
        simulation=best_sim,
        score=best_score,
        reason=reason,
        candidates=candidates,
    )
