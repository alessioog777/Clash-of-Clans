"""Unified Home Village advisor combining upgrades, resources, army, layout, and attack."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from cocdata import GameData, display_name, load_game_data
from coclayout import Layout, ScoreBreakdown, load_layout, score_layout
from cocplan._account_validation import assert_valid_account_profile
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.advisor_models import (
    DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    DEFAULT_FARM_RATE_PER_HOUR,
    DEFAULT_FULL_STORAGE_THRESHOLD,
    TIER_REASON_DE,
    VALID_ADVISOR_MODES,
    Advice,
    AdvisorMode,
    NextExpensiveUpgrade,
    OverflowRecommendation,
    PlannedUpgrade,
    ResourcePlan,
    build_resource_plan,
    config_for_mode,
    tier_sort_key,
)
from cocplan.army_choice import choose_army
from cocplan.attack_models import AttackPlan, EnemyBase, LootAvailable
from cocplan.attack_planner import plan_attack
from cocplan.menu_config import (
    DEFAULT_MENU_DECISION_CONFIG,
    DEFAULT_STORAGE_ID_BY_RESOURCE,
    MenuDecisionConfig,
)
from cocplan.pricing import (
    analyze_pricing,
    discount_priority_key,
    resolve_effective_cost,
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

_RawItem = tuple[str, Literal["building", "trap", "hero"], int, int, int, str, int, bool]


def _collect_regular_candidates(
    profile: AccountProfile,
    cfg: MenuDecisionConfig,
    gd: GameData,
    *,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    discount_factor: float | None = None,
) -> tuple[list[tuple[tuple[Any, ...], PlannedUpgrade]], bool]:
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
    effective_costs: list[int] = []
    for eid, _kind, _fr, to, normal_cost, res, _dur, _is_new in raw_items:
        eff_cost = resolve_effective_cost(
            eid, to, normal_cost, price_overrides=price_overrides, discount_factor=discount_factor
        )
        effective_costs.append(eff_cost)
        st = profile.storages.get(res)
        if st is not None and eff_cost > st.capacity and res in storage_by_res:
            bottleneck_storages.add(storage_by_res[res])
    frozen_bn = frozenset(bottleneck_storages)
    discount_active = discount_factor is not None and discount_factor < 1.0

    ranked: list[tuple[tuple[Any, ...], PlannedUpgrade]] = []
    for (eid, kind, fr, to, normal_cost, res, dur, is_new), eff_cost in zip(
        raw_items, effective_costs, strict=True
    ):
        t_idx, p_idx, t_name = tier_sort_key(eid, is_new, frozen_bn, cfg)
        reason = TIER_REASON_DE.get(t_name, "Priorisiertes Upgrade")
        saved = max(0, normal_cost - eff_cost)
        if discount_active and saved > 0:
            reason = f"{reason} (Rabatt-Event: spart {saved:,} {res})"
        item = PlannedUpgrade(
            entity_id=eid,
            display_name=display_name(eid),
            entity_kind=kind,
            from_level=fr,
            to_level=to,
            cost=eff_cost,
            resource=res,
            build_time_seconds=dur,
            priority_tier=t_name,
            reason=reason,
        )
        if discount_active:
            sort_key: tuple[Any, ...] = discount_priority_key(
                eid, to, normal_cost, eff_cost, res, t_idx, p_idx, t_name, dur
            )
        else:
            sort_key = (t_idx, p_idx, fr, eff_cost, dur, eid)
        ranked.append((sort_key, item))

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
    *,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    discount_factor: float | None = None,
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
        wall_cost = resolve_effective_cost(
            "wall",
            lvl + 1,
            nxt.cost,
            price_overrides=price_overrides,
            discount_factor=discount_factor,
        )
        options = [nxt.resource] + ([nxt.alt_resource] if nxt.alt_resource else [])
        affordable = [r for r in options if available.get(r, 0) >= wall_cost]
        if affordable:
            best_res = max(affordable, key=lambda r: (available[r], r))
            return PlannedUpgrade(
                entity_id="wall",
                display_name=display_name("wall"),
                entity_kind="wall",
                from_level=lvl,
                to_level=lvl + 1,
                cost=wall_cost,
                resource=best_res,
                build_time_seconds=0,
                priority_tier="wall",
                reason=TIER_REASON_DE["wall"],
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
    menu_rows: Sequence[Mapping[str, Any]] | None = None,
    discount_factor: float | None = None,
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
    if discount_factor is not None and (
        type(discount_factor) not in (int, float) or not (0.0 < float(discount_factor) <= 1.0)
    ):
        raise ValueError(f"discount_factor must be in (0.0, 1.0] or None, got {discount_factor!r}")

    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    notes: list[str] = []
    price_overrides: dict[tuple[str, int], int] | None = None
    effective_discount = float(discount_factor) if discount_factor is not None else None
    if menu_rows is not None:
        pricing = analyze_pricing(menu_rows, game_data=gd)
        price_overrides = pricing.price_overrides
        notes.extend(pricing.warnings)
        if effective_discount is None:
            effective_discount = pricing.discount_factor
    if effective_discount is not None and effective_discount < 1.0:
        pct = round((1.0 - effective_discount) * 100.0)
        notes.append(
            f"Rabatt-Event aktiv ({pct}% Rabatt, Faktor {effective_discount:.2f}): "
            f"teure Upgrades (Helden, Rathaus-nahe Gebäude) haben Vorrang für maximale Ersparnis."
        )

    base_cfg = DEFAULT_MENU_DECISION_CONFIG if menu_config is None else menu_config
    cfg = config_for_mode(mode, base_cfg)
    ranked_pairs, non_deco_regular_remains = _collect_regular_candidates(
        profile,
        cfg,
        gd,
        price_overrides=price_overrides,
        discount_factor=effective_discount,
    )
    ranked_candidates = [item for _, item in ranked_pairs]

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
                th_cost = resolve_effective_cost(
                    "town_hall",
                    th_next,
                    th_lvl.cost,
                    price_overrides=price_overrides,
                    discount_factor=effective_discount,
                )
                th_item = PlannedUpgrade(
                    entity_id="town_hall",
                    display_name=display_name("town_hall"),
                    entity_kind="town_hall",
                    from_level=profile.town_hall_level,
                    to_level=th_next,
                    cost=th_cost,
                    resource=th_lvl.resource,
                    build_time_seconds=th_lvl.build_time_seconds,
                    priority_tier="town_hall",
                    reason=TIER_REASON_DE["town_hall"],
                )
                if slots > 0 and remaining_res.get(th_lvl.resource, 0) >= th_cost:
                    selected.append(th_item)
                    remaining_res[th_lvl.resource] -= th_cost
                else:
                    unselected.insert(0, th_item)
        elif not selected and slots > 0:
            wall_choice = _cheapest_wall_upgrade(
                profile,
                remaining_res,
                gd,
                price_overrides=price_overrides,
                discount_factor=effective_discount,
            )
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
        price_overrides=price_overrides,
        discount_factor=effective_discount,
        hero_blocked=(heroes_in_upgrade >= 1),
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
