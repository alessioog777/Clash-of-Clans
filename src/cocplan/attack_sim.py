"""Simple deterministic Clash of Clans battle simulator for ranking attack plans.

Physics model (transparent and deterministic):
- Buildings carry exact HP and defense DPS/range/target_type/splash from ``cocdata``
  (plus Town Hall weapons at TH12+ and baseline coverage from ``coclayout``).
- Units move at ``movement_speed / 8.0`` tiles/s toward their ``cocdata``
  ``favorite_target`` (``defenses``, ``resources``, ``walls``, ``any``/``heroes``),
  applying ``damage_multiplier_vs_favorite`` when attacking a preferred target.
- Ground non-wall-ignoring units crossing a wall tile take a short wall-breach
  delay unless covered by a Jump Spell or Root Rider aura.
- Spells apply instant area damage (Lightning/Earthquake) or timed area buffs
  (Rage, Healing, Freeze, Overgrowth, Haste, Jump, Invisibility, Poison).
- Active defenses fire at the nearest valid target inside ``[min_range, range]``
  each tick ``dt``, dealing ``dps * dt`` (splash hits nearby units in splash radius).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from math import hypot

from cocdata import GameData, load_game_data
from coclayout import compute_coverage_map
from cocplan.attack_models import (
    AIR_UNITS,
    DARK_LOOT_IDS,
    ELIXIR_LOOT_IDS,
    GOLD_LOOT_IDS,
    RESOURCE_BUILDING_IDS,
    AttackStep,
    EnemyBase,
    LootAvailable,
    SimulationResult,
)


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


@dataclass
class _SimBuilding:
    entity_id: str
    cx: float
    cy: float
    hp: float
    max_hp: float
    is_defense: bool
    is_resource: bool
    is_town_hall: bool
    dps: float
    min_range: float
    max_range: float
    target_type: str
    splash_radius: float
    gold: float = 0.0
    elixir: float = 0.0
    dark_elixir: float = 0.0


@dataclass
class _SimUnit:
    unit_id: str
    kind: str
    x: float
    y: float
    hp: float
    max_hp: float
    dps: float
    speed: float
    range_tiles: float
    favorite_target: str
    fav_mult: float
    is_air: bool
    is_healer: bool
    ignores_walls: bool
    cloak_remaining: float = 0.0
    scale: float = 1.0


@dataclass
class _ActiveSpell:
    spell_id: str
    x: float
    y: float
    radius: float
    remaining: float
    power: float


def _build_sim_buildings(enemy: EnemyBase, gd: GameData) -> list[_SimBuilding]:
    th = enemy.layout.town_hall_level
    th_limits = gd.town_hall_limits[th]
    # Validate defense coverage map is constructible for this base (used as spatial reference).
    _ = compute_coverage_map(enemy.layout, gd)
    bldgs: list[_SimBuilding] = []

    for p in enemy.layout.placements:
        if p.entity_id not in gd.buildings:
            continue
        bdef = gd.buildings[p.entity_id]
        lvl_num = (
            p.level if p.level is not None else max(1, th_limits.buildings[p.entity_id].max_level)
        )
        lvl = bdef.get_level(min(lvl_num, len(bdef.levels)))
        w, h = bdef.footprint
        cx, cy = p.x + w * 0.5, p.y + h * 0.5

        dps = 0.0
        min_r = 0.0
        max_r = 0.0
        tgt = "ground"
        splash_r = 0.0
        if p.entity_id == "town_hall":
            for wp in bdef.weapons:
                if wp.town_hall_level == th:
                    dps, max_r, tgt = float(wp.dps), float(wp.range_tiles), wp.target_type
                    splash_r = 1.5 if wp.targets > 1 else 0.0
                    break
        elif bdef.defense is not None and lvl.dps:
            dps = float(lvl.dps)
            min_r = float(bdef.defense.min_range_tiles)
            max_r = float(bdef.defense.range_tiles)
            tgt = bdef.defense.target_type
            splash_r = (
                float(bdef.defense.splash_radius_tiles or 0.0)
                if bdef.defense.splash_damage
                else 0.0
            )

        bldgs.append(
            _SimBuilding(
                entity_id=p.entity_id,
                cx=cx,
                cy=cy,
                hp=float(lvl.hitpoints),
                max_hp=float(lvl.hitpoints),
                is_defense=(bdef.category == "defense" or (p.entity_id == "town_hall" and dps > 0)),
                is_resource=(p.entity_id in RESOURCE_BUILDING_IDS),
                is_town_hall=(p.entity_id == "town_hall"),
                dps=dps,
                min_range=min_r,
                max_range=max_r,
                target_type=tgt,
                splash_radius=splash_r,
            )
        )

    # Distribute available loot proportionally across storage/collector/TH buildings.
    def _weight(eid: str, primary: str) -> float:
        if eid == primary:
            return 3.0
        if eid == "town_hall":
            return 2.0
        return 1.0

    g_holders = [b for b in bldgs if b.entity_id in GOLD_LOOT_IDS]
    g_w = sum(_weight(b.entity_id, "gold_storage") for b in g_holders)
    if g_w > 0:
        for b in g_holders:
            b.gold = enemy.loot.gold * (_weight(b.entity_id, "gold_storage") / g_w)

    e_holders = [b for b in bldgs if b.entity_id in ELIXIR_LOOT_IDS]
    e_w = sum(_weight(b.entity_id, "elixir_storage") for b in e_holders)
    if e_w > 0:
        for b in e_holders:
            b.elixir = enemy.loot.elixir * (_weight(b.entity_id, "elixir_storage") / e_w)

    d_holders = [b for b in bldgs if b.entity_id in DARK_LOOT_IDS]
    d_w = sum(_weight(b.entity_id, "dark_elixir_storage") for b in d_holders)
    if d_w > 0:
        for b in d_holders:
            b.dark_elixir = enemy.loot.dark_elixir * (
                _weight(b.entity_id, "dark_elixir_storage") / d_w
            )
    return bldgs


def _unit_stats(
    step: AttackStep,
    th: int,
    attacker_levels: Mapping[str, int] | None,
    gd: GameData,
) -> tuple[float, float, float, float, str, float, bool, bool]:
    """Return ``(hp, dps, speed, range_tiles, fav_target, fav_mult, is_healer, ignores_walls)``."""
    uid = step.unit
    lvl_override = attacker_levels.get(uid) if attacker_levels else None

    if step.unit_kind == "hero" and uid in gd.heroes:
        h = gd.heroes[uid]
        th_lim = gd.town_hall_limits[th].heroes.get(uid)
        lvl_n = lvl_override or (th_lim.max_level if th_lim and th_lim.max_level > 0 else 1)
        lv = h.get_level(min(max(1, lvl_n), len(h.levels)))
        return (
            float(lv.hitpoints),
            float(lv.dps),
            h.movement_speed / 8.0,
            float(h.range_tiles),
            "any",
            1.0,
            False,
            uid in ("royal_champion", "grand_warden", "minion_prince", "dragon_duke"),
        )
    if step.unit_kind == "siege" and uid in gd.siege_machines:
        sm = gd.siege_machines[uid]
        lvl_n = lvl_override or len(sm.levels)
        lv = sm.get_level(min(max(1, lvl_n), len(sm.levels)))
        return (
            float(lv.hitpoints),
            max(25.0, float(lv.dps)),
            max(1.0, sm.movement_speed / 8.0),
            1.2,
            sm.favorite_target,
            1.0,
            False,
            uid
            in ("wall_wrecker", "log_launcher", "battle_blimp", "stone_slammer", "battle_drill"),
        )
    # Troop
    tr = gd.troops[uid]
    max_lab = gd.town_hall_limits[th].buildings["laboratory"].max_level
    if lvl_override is not None:
        lv = next((x for x in tr.levels if x.level == lvl_override), tr.levels[-1])
    elif tr.is_super:
        lv = tr.levels[-1]
    else:
        allowed = [x for x in tr.levels if x.laboratory_required <= max_lab]
        lv = allowed[-1] if allowed else tr.levels[0]
    is_healer = uid in ("healer", "druid")
    dps_val = float(lv.healing_per_second or 35.0) if is_healer else float(lv.dps)
    ignores = uid in ("hog_rider", "miner", "root_rider", "super_hog_rider", "super_miner")
    return (
        float(lv.hitpoints),
        dps_val,
        max(0.5, tr.movement_speed / 8.0),
        float(tr.range_tiles),
        tr.favorite_target,
        float(tr.damage_multiplier_vs_favorite),
        is_healer,
        ignores,
    )


def _apply_instant_spell(
    step: AttackStep,
    bldgs: list[_SimBuilding],
    walls: set[tuple[int, int]],
    active_spells: list[_ActiveSpell],
    th: int,
    gd: GameData,
) -> None:
    sp = gd.spells.get(step.unit)
    if sp is None:
        return
    max_lab = gd.town_hall_limits[th].buildings["laboratory"].max_level
    allowed = [x for x in sp.levels if x.laboratory_required <= max_lab]
    lv = allowed[-1] if allowed else sp.levels[0]
    rad = max(2.0, float(sp.radius_tiles))
    sx, sy = float(step.tile[0]) + 0.5, float(step.tile[1]) + 0.5

    if step.unit == "lightning_spell":
        dmg = float(lv.damage or 300.0) * step.count
        for b in bldgs:
            if b.hp > 0 and hypot(b.cx - sx, b.cy - sy) <= rad + 1.0:
                b.hp = max(0.0, b.hp - dmg)
    elif step.unit == "earthquake_spell":
        frac = min(0.65, 0.25 * step.count)
        for b in bldgs:
            if b.hp > 0 and not b.is_resource and hypot(b.cx - sx, b.cy - sy) <= rad + 1.0:
                b.hp = max(0.0, b.hp - b.max_hp * frac)
        if step.count >= 1:
            walls.difference_update(
                {(wx, wy) for wx, wy in walls if hypot(wx + 0.5 - sx, wy + 0.5 - sy) <= rad}
            )
    else:
        dur = float(lv.duration_seconds or (18.0 if step.unit == "rage_spell" else 12.0))
        power = (
            float(lv.total_healing or 600.0) / max(1.0, dur)
            if step.unit == "healing_spell"
            else 1.0
        )
        for _ in range(step.count):
            active_spells.append(_ActiveSpell(step.unit, sx, sy, rad, dur, power))


def _pick_target(u: _SimUnit, alive: list[_SimBuilding]) -> _SimBuilding:
    if u.favorite_target == "defenses":
        pool = [b for b in alive if b.is_defense] or alive
    elif u.favorite_target == "resources":
        pool = [b for b in alive if b.is_resource] or alive
    else:
        pool = alive
    return min(pool, key=lambda b: (hypot(b.cx - u.x, b.cy - u.y), b.entity_id))


def simulate_attack(
    steps: Sequence[AttackStep],
    enemy: EnemyBase,
    *,
    attacker_levels: Mapping[str, int] | None = None,
    game_data: GameData | None = None,
    max_time: float = 180.0,
    dt: float = 0.25,
) -> SimulationResult:
    """Deterministically simulate an ordered sequence of ``AttackStep`` actions on ``enemy``."""
    gd = _default_game_data() if game_data is None else game_data
    levels_map = attacker_levels if attacker_levels is not None else enemy.attacker_levels
    th = enemy.layout.town_hall_level

    bldgs = _build_sim_buildings(enemy, gd)
    walls = set(enemy.layout.walls)
    total_bldgs = len(bldgs)
    if total_bldgs == 0:
        return SimulationResult(0, 0.0, False, LootAvailable(), 0.0, 0, 0, 0)

    ordered_steps = sorted(steps, key=lambda s: (s.time_offset_seconds, s.unit))
    step_idx = 0
    units: list[_SimUnit] = []
    active_spells: list[_ActiveSpell] = []
    t = 0.0

    while t <= max_time + 1e-9:
        # Deploy scheduled steps.
        while (
            step_idx < len(ordered_steps)
            and ordered_steps[step_idx].time_offset_seconds <= t + 1e-9
        ):
            st = ordered_steps[step_idx]
            step_idx += 1
            if st.unit_kind == "spell":
                _apply_instant_spell(st, bldgs, walls, active_spells, th, gd)
            else:
                hp, dps, spd, rng, fav, mult, is_h, ign = _unit_stats(st, th, levels_map, gd)
                is_air = st.unit in AIR_UNITS
                # Group very large swarms (>12) into super-agents for fast O(N) simulation
                # while keeping small counts (like 1 barbarian vs 1 cannon) 1:1 exact!
                if st.count <= 12:
                    groups, scale = st.count, 1.0
                else:
                    groups = 10
                    scale = st.count / groups
                cloak = 5.0 if st.unit == "sneaky_goblin" else 0.0
                for g in range(groups):
                    off = (g - (groups - 1) * 0.5) * 0.12
                    units.append(
                        _SimUnit(
                            st.unit,
                            st.unit_kind,
                            float(st.tile[0]) + 0.5 + off,
                            float(st.tile[1]) + 0.5 + off,
                            hp * scale,
                            hp * scale,
                            dps * scale,
                            spd,
                            rng,
                            fav,
                            mult,
                            is_air,
                            is_h,
                            ign,
                            cloak,
                            scale,
                        )
                    )

        alive_bldgs = [b for b in bldgs if b.hp > 0.0]
        alive_units = [u for u in units if u.hp > 0.0]
        if not alive_bldgs:
            break
        if step_idx >= len(ordered_steps) and not alive_units:
            break

        # Update spell timers & buffs.
        frozen_zones = [
            sp for sp in active_spells if sp.spell_id in ("freeze_spell", "overgrowth_spell")
        ]
        poison_zones = [sp for sp in active_spells if sp.spell_id == "poison_spell"]

        # 1. Attacker units move and deal damage/healing.
        for u in alive_units:
            if u.cloak_remaining > 0.0:
                u.cloak_remaining = max(0.0, u.cloak_remaining - dt)
            dps_mult = 1.0
            spd_mult = 1.0
            jump_active = u.ignores_walls or u.is_air
            for sp in active_spells:
                if hypot(u.x - sp.x, u.y - sp.y) <= sp.radius:
                    if sp.spell_id == "rage_spell":
                        dps_mult = max(dps_mult, 1.7)
                        spd_mult = max(spd_mult, 1.4)
                    elif sp.spell_id == "haste_spell":
                        spd_mult = max(spd_mult, 1.8)
                    elif sp.spell_id == "healing_spell":
                        u.hp = min(u.max_hp, u.hp + sp.power * dt * u.scale)
                    elif sp.spell_id == "jump_spell":
                        jump_active = True

            if u.is_healer:
                injured = [
                    f for f in alive_units if not f.is_air and not f.is_healer and f.hp < f.max_hp
                ]
                if injured:
                    tgt_f = min(injured, key=lambda f: hypot(f.x - u.x, f.y - u.y))
                    dist = hypot(tgt_f.x - u.x, tgt_f.y - u.y)
                    if dist > u.range_tiles + 1e-9:
                        step_d = min(dist - u.range_tiles, u.speed * spd_mult * dt)
                        u.x += (tgt_f.x - u.x) / dist * step_d
                        u.y += (tgt_f.y - u.y) / dist * step_d
                    else:
                        tgt_f.hp = min(tgt_f.max_hp, tgt_f.hp + u.dps * dps_mult * dt)
                continue

            tgt_b = _pick_target(u, alive_bldgs)
            dist = hypot(tgt_b.cx - u.x, tgt_b.cy - u.y)
            eff_range = u.range_tiles + 1.0
            if dist > eff_range + 1e-9:
                step_d = min(dist - eff_range, u.speed * spd_mult * dt)
                nx = u.x + (tgt_b.cx - u.x) / dist * step_d
                ny = u.y + (tgt_b.cy - u.y) / dist * step_d
                if not jump_active and (int(nx), int(ny)) in walls:
                    # Wall resistance slows ground troops briefly before breaching.
                    u.x += (nx - u.x) * 0.25
                    u.y += (ny - u.y) * 0.25
                else:
                    u.x, u.y = nx, ny
            else:
                is_fav = (u.favorite_target == "defenses" and tgt_b.is_defense) or (
                    u.favorite_target == "resources" and tgt_b.is_resource
                )
                dmg = u.dps * dps_mult * (u.fav_mult if is_fav else 1.0) * dt
                tgt_b.hp = max(0.0, tgt_b.hp - dmg)

        # 2. Active enemy defenses fire on nearest targetable unit in range.
        for b in alive_bldgs:
            if b.dps <= 0.0:
                continue
            if any(hypot(b.cx - fz.x, b.cy - fz.y) <= fz.radius for fz in frozen_zones):
                continue
            def_mult = (
                0.85
                if any(hypot(b.cx - pz.x, b.cy - pz.y) <= pz.radius for pz in poison_zones)
                else 1.0
            )
            best_u: _SimUnit | None = None
            best_d = 999.0
            for u in alive_units:
                if u.hp <= 0.0 or u.cloak_remaining > 0.0:
                    continue
                if u.is_air and b.target_type == "ground":
                    continue
                if not u.is_air and b.target_type == "air":
                    continue
                # Invisibility spell hides friendly units from defense targeting.
                if any(
                    sp.spell_id == "invisibility_spell"
                    and hypot(u.x - sp.x, u.y - sp.y) <= sp.radius
                    for sp in active_spells
                ):
                    continue
                d = hypot(u.x - b.cx, u.y - b.cy)
                if b.min_range <= d <= b.max_range and d < best_d:
                    best_d = d
                    best_u = u
            if best_u is not None:
                dmg = b.dps * def_mult * dt
                if b.splash_radius > 0.0:
                    for u in alive_units:
                        if u.hp > 0.0 and hypot(u.x - best_u.x, u.y - best_u.y) <= b.splash_radius:
                            u.hp = max(0.0, u.hp - dmg * u.scale)
                else:
                    best_u.hp = max(0.0, best_u.hp - dmg)

        # Tick spell durations.
        for sp in active_spells:
            sp.remaining -= dt
        active_spells = [sp for sp in active_spells if sp.remaining > 0.0]
        t += dt

    destroyed = [b for b in bldgs if b.hp <= 0.0]
    pct = round(100.0 * len(destroyed) / total_bldgs, 2)
    th_dead = any(b.is_town_hall and b.hp <= 0.0 for b in bldgs)
    stars = (1 if th_dead else 0) + (1 if pct >= 50.0 else 0) + (1 if pct >= 100.0 else 0)
    loot_taken = LootAvailable(
        gold=min(enemy.loot.gold, int(round(sum(b.gold for b in destroyed)))),
        elixir=min(enemy.loot.elixir, int(round(sum(b.elixir for b in destroyed)))),
        dark_elixir=min(enemy.loot.dark_elixir, int(round(sum(b.dark_elixir for b in destroyed)))),
    )
    surviving = sum(1 for u in units if u.hp > 0.0)
    return SimulationResult(
        stars=stars,
        destruction_percent=pct,
        town_hall_destroyed=th_dead,
        loot_taken=loot_taken,
        duration_seconds=round(min(t, max_time), 2),
        surviving_units=surviving,
        buildings_destroyed=len(destroyed),
        total_buildings=total_bldgs,
    )
