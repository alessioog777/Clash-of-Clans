"""Unified Home Village advisor combining upgrades, resources, army, layout, and attack."""

from typing import Literal

from cocdata import GameData, display_name, load_game_data
from coclayout import Layout, ScoreBreakdown, load_layout, score_layout
from cocplan._account_validation import assert_valid_account_profile
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.advisor_models import (
    DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    DEFAULT_FARM_RATE_PER_HOUR,
    DEFAULT_FULL_STORAGE_THRESHOLD,
    VALID_ADVISOR_MODES,
    Advice,
    AdvisorMode,
    NextExpensiveUpgrade,
    OverflowRecommendation,
    PlannedUpgrade,
    ResourcePlan,
    build_resource_plan,
)
from cocplan.army_choice import choose_army
from cocplan.attack_models import AttackPlan, EnemyBase, LootAvailable
from cocplan.attack_planner import plan_attack
from cocplan.menu_config import (
    DEFAULT_MENU_DECISION_CONFIG,
    DEFAULT_STORAGE_ID_BY_RESOURCE,
    MenuDecisionConfig,
)

__all__ = [
    "DEFAULT_DARK_ELIXIR_RATE_PER_HOUR",
    "DEFAULT_FARM_RATE_PER_HOUR",
    "DEFAULT_FULL_STORAGE_THRESHOLD",
    "Advice",
    "AdvisorMode",
    "NextExpensiveUpgrade",
    "OverflowRecommendation",
    "PlannedUpgrade",
    "ResourcePlan",
    "advise",
]

_WAR_TIER_ORDER: tuple[str, ...] = (
    "core_offense",
    "heroes",
    "offense_buildings",
    "key_defenses",
    "other_defenses",
    "resource_buildings",
    "traps",
)

_TIER_REASON_DE: dict[str, str] = {
    "new_building": "Neues Gebäude/Falle — Pflicht für das aktuelle Rathaus und hoher Mehrwert",
    "core_offense": "Kern-Offensive (Truppen-, Helden- oder Ausrüstungskapazität)",
    "heroes": "Helden-Ausbau (hoher Dauerwert für Farm und Krieg)",
    "storage_bottleneck": "Lager-Engpass: Kapazität reicht nicht für anstehende Upgrades",
    "offense_buildings": "Offensiv-Gebäude (schaltet Truppen, Zauber oder Belagerung frei)",
    "resource_buildings": "Ressourcen-Gebäude (Lager & Sammler)",
    "key_defenses": "Schlüssel-Verteidigung mit höchstem Schutz pro Bautag",
    "other_defenses": "Standard-Verteidigung",
    "other_buildings": "Sonstiges Gebäude",
    "traps": "Falle (geringe Bauzeit, nach Verteidigungen)",
    "wall": "Mauer-Fallback: kein reguläres Upgrade bezahlbar",
    "town_hall": "Alle regulären Gebäude, Fallen, Helden und Mauern sind max (nur Deko übrig)",
}

_RawItem = tuple[str, Literal["building", "trap", "hero"], int, int, int, str, int, bool]


def _config_for_mode(mode: AdvisorMode, base: MenuDecisionConfig) -> MenuDecisionConfig:
    if mode == "farm":
        return base
    tier_map = dict(base.priority_tiers)
    reordered: list[tuple[str, tuple[str, ...]]] = []
    for name in _WAR_TIER_ORDER:
        if name in tier_map:
            reordered.append((name, tier_map.pop(name)))
    for name, _members in base.priority_tiers:
        if name in tier_map:
            reordered.append((name, tier_map.pop(name)))
    return MenuDecisionConfig(
        allow_town_hall_upgrade=base.allow_town_hall_upgrade,
        town_hall_max_price=base.town_hall_max_price,
        keep_one_hero_for_attacks=base.keep_one_hero_for_attacks,
        promote_storage_bottlenecks=base.promote_storage_bottlenecks,
        resource_reserves=base.resource_reserves,
        known_event_discounts=base.known_event_discounts,
        price_rounding_tolerance=base.price_rounding_tolerance,
        deco_only_ids=base.deco_only_ids,
        priority_tiers=tuple(reordered),
    )


def _tier_sort_key(
    entity_id: str,
    is_new: bool,
    bottleneck_storages: frozenset[str],
    cfg: MenuDecisionConfig,
) -> tuple[int, int, str]:
    if is_new:
        return (-1, 0, "new_building")
    tier_idx, pos_in_tier, tier_name = cfg.tier_rank(entity_id)
    if cfg.promote_storage_bottlenecks and entity_id in bottleneck_storages:
        heroes_idx = next(
            (i for i, (name, _) in enumerate(cfg.priority_tiers) if name == "heroes"),
            1,
        )
        return (heroes_idx, 1000 + pos_in_tier, "storage_bottleneck")
    return (tier_idx, pos_in_tier, tier_name)


def _collect_regular_candidates(
    profile: AccountProfile,
    cfg: MenuDecisionConfig,
    gd: GameData,
) -> tuple[list[tuple[tuple[int, int, int, int, int, str], PlannedUpgrade]], bool]:
    """Return sorted non-wall/non-TH/non-deco candidates and whether any regular work remains."""
    th = profile.town_hall_level
    limits = gd.town_hall_limits[th]
    raw_items: list[_RawItem] = []

    for bid, lim in sorted(limits.buildings.items()):
        if bid in ("town_hall", "wall") or bid in cfg.deco_only_ids or lim.max_count == 0:
            continue
        bdef = gd.buildings[bid]
        placed = list(profile.buildings.get(bid, ()))
        for _ in range(lim.max_count - len(placed)):
            l1 = bdef.get_level(1)
            raw_items.append(
                (bid, "building", 0, 1, l1.cost, l1.resource, l1.build_time_seconds, True)
            )
        for cur in placed:
            if cur < lim.max_level:
                nxt = bdef.get_level(cur + 1)
                raw_items.append(
                    (
                        bid,
                        "building",
                        cur,
                        cur + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.build_time_seconds,
                        False,
                    )
                )

    for tid, lim in sorted(limits.traps.items()):
        if lim.max_count == 0:
            continue
        tdef = gd.traps[tid]
        placed = list(profile.traps.get(tid, ()))
        for _ in range(lim.max_count - len(placed)):
            l1 = tdef.get_level(1)
            raw_items.append((tid, "trap", 0, 1, l1.cost, l1.resource, l1.build_time_seconds, True))
        for cur in placed:
            if cur < lim.max_level:
                nxt = tdef.get_level(cur + 1)
                raw_items.append(
                    (
                        tid,
                        "trap",
                        cur,
                        cur + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.build_time_seconds,
                        False,
                    )
                )

    any_hero_remaining = False
    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count == 0:
            continue
        hdef = gd.heroes[hid]
        hstate = profile.heroes.get(hid)
        if hstate is None:
            any_hero_remaining = True
            l1 = hdef.get_level(1)
            raw_items.append(
                (hid, "hero", 0, 1, l1.cost, l1.resource, l1.upgrade_time_seconds, True)
            )
            continue
        if hstate.level < lim.max_level:
            any_hero_remaining = True
            if hstate.status == "ready":
                nxt = hdef.get_level(hstate.level + 1)
                raw_items.append(
                    (
                        hid,
                        "hero",
                        hstate.level,
                        hstate.level + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.upgrade_time_seconds,
                        False,
                    )
                )

    storage_by_res = dict(DEFAULT_STORAGE_ID_BY_RESOURCE)
    bottleneck_storages: set[str] = set()
    for _eid, _kind, _fr, _to, cost, res, _dur, _is_new in raw_items:
        st = profile.storages.get(res)
        if st is not None and cost > st.capacity and res in storage_by_res:
            bottleneck_storages.add(storage_by_res[res])
    frozen_bn = frozenset(bottleneck_storages)

    ranked: list[tuple[tuple[int, int, int, int, int, str], PlannedUpgrade]] = []
    for eid, kind, fr, to, cost, res, dur, is_new in raw_items:
        t_idx, p_idx, t_name = _tier_sort_key(eid, is_new, frozen_bn, cfg)
        item = PlannedUpgrade(
            entity_id=eid,
            display_name=display_name(eid),
            entity_kind=kind,
            from_level=fr,
            to_level=to,
            cost=cost,
            resource=res,
            build_time_seconds=dur,
            priority_tier=t_name,
            reason=_TIER_REASON_DE.get(t_name, "Priorisiertes Upgrade"),
        )
        ranked.append(((t_idx, p_idx, fr, cost, dur, eid), item))

    ranked.sort(key=lambda pair: pair[0])
    return ranked, bool(raw_items) or any_hero_remaining


def _has_upgradeable_walls(profile: AccountProfile, gd: GameData) -> bool:
    wall_lim = gd.town_hall_limits[profile.town_hall_level].buildings.get("wall")
    if wall_lim is None or wall_lim.max_count == 0:
        return False
    if sum(profile.walls.values()) < wall_lim.max_count:
        return True
    return any(lvl < wall_lim.max_level for lvl in profile.walls)


def _cheapest_wall_upgrade(
    profile: AccountProfile,
    available: dict[str, int],
    gd: GameData,
) -> PlannedUpgrade | None:
    wall_lim = gd.town_hall_limits[profile.town_hall_level].buildings.get("wall")
    if wall_lim is None or wall_lim.max_count == 0:
        return None
    wdef = gd.buildings["wall"]
    levels = sorted(
        lvl for lvl, cnt in profile.walls.items() if cnt > 0 and lvl < wall_lim.max_level
    )
    for lvl in levels:
        nxt = wdef.get_level(lvl + 1)
        options = [nxt.resource] + ([nxt.alt_resource] if nxt.alt_resource else [])
        affordable = [r for r in options if available.get(r, 0) >= nxt.cost]
        if affordable:
            best_res = max(affordable, key=lambda r: (available[r], r))
            return PlannedUpgrade(
                entity_id="wall",
                display_name=display_name("wall"),
                entity_kind="wall",
                from_level=lvl,
                to_level=lvl + 1,
                cost=nxt.cost,
                resource=best_res,
                build_time_seconds=0,
                priority_tier="wall",
                reason=_TIER_REASON_DE["wall"],
            )
    return None


def advise(
    profile: AccountProfile,
    mode: AdvisorMode = "farm",
    *,
    max_upgrades: int | None = None,
    farm_rate_per_hour: int = DEFAULT_FARM_RATE_PER_HOUR,
    dark_elixir_rate_per_hour: int = DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    full_storage_threshold: float = DEFAULT_FULL_STORAGE_THRESHOLD,
    menu_config: MenuDecisionConfig | None = None,
    game_data: GameData | None = None,
) -> Advice:
    """Produce a complete deterministic upgrade, resource, army, layout, and attack plan."""
    if mode not in VALID_ADVISOR_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")
    if type(farm_rate_per_hour) is not int or farm_rate_per_hour <= 0:
        raise ValueError(f"farm_rate_per_hour must be an int > 0, got {farm_rate_per_hour!r}")
    if type(dark_elixir_rate_per_hour) is not int or dark_elixir_rate_per_hour <= 0:
        raise ValueError(
            f"dark_elixir_rate_per_hour must be an int > 0, got {dark_elixir_rate_per_hour!r}"
        )
    if max_upgrades is not None and (type(max_upgrades) is not int or max_upgrades < 0):
        raise ValueError(f"max_upgrades must be an int >= 0 or None, got {max_upgrades!r}")

    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    base_cfg = DEFAULT_MENU_DECISION_CONFIG if menu_config is None else menu_config
    cfg = _config_for_mode(mode, base_cfg)
    ranked_pairs, non_deco_regular_remains = _collect_regular_candidates(profile, cfg, gd)
    ranked_candidates = [item for _, item in ranked_pairs]

    notes: list[str] = []
    upgrading_heroes = profile.upgrading_heroes()
    if upgrading_heroes:
        hero_names = ", ".join(display_name(h) for h in upgrading_heroes)
        notes.append(
            f"Helden-Regel aktiv (max. 1 Held gleichzeitig im Ausbau): "
            f"{hero_names} ist bereits im Ausbau — weitere Helden werden übersprungen."
        )

    remaining_res = {res: profile.storages[res].amount for res in HV_RESOURCES}
    slots = (
        profile.builders.free if max_upgrades is None else min(max_upgrades, profile.builders.free)
    )
    selected: list[PlannedUpgrade] = []
    unselected: list[PlannedUpgrade] = []
    heroes_in_upgrade = len(upgrading_heroes)

    if profile.builders.free == 0:
        notes.append(
            f"Kein freier Bauarbeiter ({profile.builders.free}/{profile.builders.total} frei) — "
            f"aktuell kann kein Upgrade gestartet werden."
        )
        unselected.extend(ranked_candidates)
    else:
        for cand in ranked_candidates:
            if cand.entity_kind == "hero" and heroes_in_upgrade >= 1:
                unselected.append(cand)
                continue
            if slots > 0 and remaining_res.get(cand.resource, 0) >= cand.cost:
                selected.append(cand)
                remaining_res[cand.resource] -= cand.cost
                slots -= 1
                if cand.entity_kind == "hero":
                    heroes_in_upgrade += 1
            else:
                unselected.append(cand)

        walls_remaining = _has_upgradeable_walls(profile, gd)
        if not non_deco_regular_remains and not walls_remaining:
            th_next = profile.town_hall_level + 1
            th_def = gd.buildings["town_hall"]
            if th_next in gd.town_hall_limits and any(lv.level == th_next for lv in th_def.levels):
                th_lvl = th_def.get_level(th_next)
                th_item = PlannedUpgrade(
                    entity_id="town_hall",
                    display_name=display_name("town_hall"),
                    entity_kind="town_hall",
                    from_level=profile.town_hall_level,
                    to_level=th_next,
                    cost=th_lvl.cost,
                    resource=th_lvl.resource,
                    build_time_seconds=th_lvl.build_time_seconds,
                    priority_tier="town_hall",
                    reason=_TIER_REASON_DE["town_hall"],
                )
                if slots > 0 and remaining_res.get(th_lvl.resource, 0) >= th_lvl.cost:
                    selected.append(th_item)
                    remaining_res[th_lvl.resource] -= th_lvl.cost
                else:
                    unselected.insert(0, th_item)
        elif not selected and slots > 0:
            wall_choice = _cheapest_wall_upgrade(profile, remaining_res, gd)
            if wall_choice is not None:
                selected.append(wall_choice)
                remaining_res[wall_choice.resource] -= wall_choice.cost

    resource_plan = build_resource_plan(
        profile=profile,
        remaining_res=remaining_res,
        unselected_candidates=unselected,
        farm_rate_per_hour=farm_rate_per_hour,
        de_rate_per_hour=dark_elixir_rate_per_hour,
        full_threshold=full_storage_threshold,
        gd=gd,
    )

    army = choose_army(
        mode=mode,
        town_hall=profile.town_hall_level,
        unlocked=profile.unlocked_army_levels(),
        camp_capacity=profile.camp_capacity(gd),
        spell_capacity=profile.spell_capacity(),
        siege_available=profile.siege_available(),
        heroes_available=profile.heroes_available(),
        game_data=gd,
    )

    layout: Layout | None = None
    layout_score: ScoreBreakdown | None = None
    attack_plan: AttackPlan | None = None
    try:
        layout = load_layout(profile.town_hall_level, mode, game_data=gd)
    except FileNotFoundError:
        notes.append(
            f"Kein vorgefertigtes Layout für TH{profile.town_hall_level} ({mode}) in coclayout."
        )
    if layout is not None:
        layout_score = score_layout(layout, game_data=gd)
        enemy = EnemyBase(
            layout=layout,
            loot=LootAvailable(
                gold=min(800_000, max(200_000, profile.storages["gold"].amount // 20)),
                elixir=min(800_000, max(200_000, profile.storages["elixir"].amount // 20)),
                dark_elixir=min(8_000, max(1_500, profile.storages["dark_elixir"].amount // 30)),
            ),
            attacker_levels=profile.unlocked_army_levels(),
        )
        attack_plan = plan_attack(army, enemy, mode=mode, game_data=gd)

    return Advice(
        mode=mode,
        town_hall_level=profile.town_hall_level,
        free_builders=profile.builders.free,
        total_builders=profile.builders.total,
        upgrades=tuple(selected),
        notes=tuple(notes),
        resource_plan=resource_plan,
        army=army,
        layout=layout,
        layout_score=layout_score,
        attack_plan=attack_plan,
    )
