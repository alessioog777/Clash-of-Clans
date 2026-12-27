"""Data models for the unified Home Village advisor."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from cocdata import GameData, display_name
from coclayout import Layout, ScoreBreakdown
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.army_models import ArmyChoice
from cocplan.attack_models import AttackPlan
from cocplan.menu_config import MenuDecisionConfig
from cocplan.pricing import resolve_effective_cost

AdvisorMode = Literal["farm", "war"]
VALID_ADVISOR_MODES: frozenset[str] = frozenset({"farm", "war"})

DEFAULT_FARM_RATE_PER_HOUR = 800_000
DEFAULT_DARK_ELIXIR_RATE_PER_HOUR = 8_000
DEFAULT_FULL_STORAGE_THRESHOLD = 0.90

_WAR_TIER_ORDER: tuple[str, ...] = (
    "core_offense",
    "heroes",
    "offense_buildings",
    "key_defenses",
    "other_defenses",
    "resource_buildings",
    "traps",
)

TIER_REASON_DE: dict[str, str] = {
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


def config_for_mode(mode: AdvisorMode, base: MenuDecisionConfig) -> MenuDecisionConfig:
    """Return a mode-adjusted ``MenuDecisionConfig`` (war mode raises defenses above resources)."""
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


def tier_sort_key(
    entity_id: str,
    is_new: bool,
    bottleneck_storages: frozenset[str],
    cfg: MenuDecisionConfig,
) -> tuple[int, int, str]:
    """Return ``(tier_idx, pos_in_tier, tier_name)`` for an upgrade candidate."""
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


@dataclass(frozen=True, slots=True)
class PlannedUpgrade:
    """One recommended Home Village upgrade with English display name and German reason."""

    entity_id: str
    display_name: str
    entity_kind: Literal["building", "trap", "hero", "wall", "town_hall"]
    from_level: int
    to_level: int
    cost: int
    resource: str
    build_time_seconds: int
    priority_tier: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "entity_kind": self.entity_kind,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "cost": self.cost,
            "resource": self.resource,
            "build_time_seconds": self.build_time_seconds,
            "priority_tier": self.priority_tier,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class NextExpensiveUpgrade:
    """Farming ETA for the next high-priority pending upgrade."""

    entity_id: str
    display_name: str
    from_level: int
    to_level: int
    cost: int
    resource: str
    available_after_plan: int
    missing_amount: int
    farm_rate_per_hour: int
    hours_to_afford: float
    storage_bottleneck: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "cost": self.cost,
            "resource": self.resource,
            "available_after_plan": self.available_after_plan,
            "missing_amount": self.missing_amount,
            "farm_rate_per_hour": self.farm_rate_per_hour,
            "hours_to_afford": self.hours_to_afford,
            "storage_bottleneck": self.storage_bottleneck,
        }


@dataclass(frozen=True, slots=True)
class OverflowRecommendation:
    """Actionable advice for a resource whose storage is near or at capacity."""

    resource: str
    fill_percent: float
    action: str
    wall_pieces_possible: int = 0
    wall_from_level: int | None = None
    wall_to_level: int | None = None
    wall_unit_cost: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "resource": self.resource,
            "fill_percent": self.fill_percent,
            "action": self.action,
            "wall_pieces_possible": self.wall_pieces_possible,
            "wall_from_level": self.wall_from_level,
            "wall_to_level": self.wall_to_level,
            "wall_unit_cost": self.wall_unit_cost,
        }


@dataclass(frozen=True, slots=True)
class ResourcePlan:
    """Farming ETA and full-storage overflow strategy."""

    farm_rate_gold_elixir_per_hour: int
    farm_rate_dark_elixir_per_hour: int
    next_expensive_upgrade: NextExpensiveUpgrade | None
    full_storages: tuple[str, ...]
    overflow_recommendations: tuple[OverflowRecommendation, ...]

    def to_dict(self) -> dict[str, Any]:
        nxt = self.next_expensive_upgrade
        return {
            "farm_rate_gold_elixir_per_hour": self.farm_rate_gold_elixir_per_hour,
            "farm_rate_dark_elixir_per_hour": self.farm_rate_dark_elixir_per_hour,
            "next_expensive_upgrade": None if nxt is None else nxt.to_dict(),
            "full_storages": list(self.full_storages),
            "overflow_recommendations": [r.to_dict() for r in self.overflow_recommendations],
        }


@dataclass(frozen=True, slots=True)
class Advice:
    """Complete Home Village advisory output."""

    mode: AdvisorMode
    town_hall_level: int
    free_builders: int
    total_builders: int
    upgrades: tuple[PlannedUpgrade, ...]
    notes: tuple[str, ...]
    resource_plan: ResourcePlan
    army: ArmyChoice
    layout: Layout | None
    layout_score: ScoreBreakdown | None
    attack_plan: AttackPlan | None

    def to_dict(self) -> dict[str, Any]:
        score_val = None if self.layout_score is None else round(self.layout_score.total, 2)
        return {
            "mode": self.mode,
            "town_hall_level": self.town_hall_level,
            "free_builders": self.free_builders,
            "total_builders": self.total_builders,
            "upgrades": [u.to_dict() for u in self.upgrades],
            "notes": list(self.notes),
            "resource_plan": self.resource_plan.to_dict(),
            "army": {
                "army_id": self.army.army_id,
                "name": self.army.name,
                "mode": self.army.mode,
                "composition": dict(self.army.composition),
                "spells": dict(self.army.spells),
                "siege": self.army.siege,
                "heroes": list(self.army.heroes),
                "equipment": {k: list(v) for k, v in self.army.equipment.items()},
                "score": round(self.army.score, 2),
                "reason": self.army.reason,
                "is_fallback": self.army.is_fallback,
            },
            "layout": (
                None
                if self.layout is None
                else {
                    "town_hall_level": self.layout.town_hall_level,
                    "mode": self.layout.mode,
                    "placements_count": len(self.layout.placements),
                    "walls_count": len(self.layout.walls),
                    "score": score_val,
                }
            ),
            "attack_plan": (
                None
                if self.attack_plan is None
                else {
                    "army_id": self.attack_plan.army_id,
                    "entry_side": self.attack_plan.entry_side,
                    "archetype": self.attack_plan.archetype,
                    "score": round(self.attack_plan.score, 2),
                    "reason": self.attack_plan.reason,
                    "simulation": {
                        "stars": self.attack_plan.simulation.stars,
                        "destruction_percent": round(
                            self.attack_plan.simulation.destruction_percent, 1
                        ),
                        "town_hall_destroyed": self.attack_plan.simulation.town_hall_destroyed,
                        "duration_seconds": round(self.attack_plan.simulation.duration_seconds, 1),
                        "loot_taken": {
                            "gold": self.attack_plan.simulation.loot_taken.gold,
                            "elixir": self.attack_plan.simulation.loot_taken.elixir,
                            "dark_elixir": self.attack_plan.simulation.loot_taken.dark_elixir,
                        },
                    },
                    "steps": [
                        {
                            "time_offset_seconds": s.time_offset_seconds,
                            "unit": s.unit,
                            "unit_kind": s.unit_kind,
                            "count": s.count,
                            "tile": list(s.tile),
                            "reason": s.reason,
                        }
                        for s in self.attack_plan.steps
                    ],
                }
            ),
        }


def build_resource_plan(
    profile: AccountProfile,
    remaining_res: dict[str, int],
    unselected_candidates: list[PlannedUpgrade],
    farm_rate_per_hour: int,
    de_rate_per_hour: int,
    full_threshold: float,
    gd: GameData,
    *,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    discount_factor: float | None = None,
    hero_blocked: bool = False,
) -> ResourcePlan:
    """Compute farming ETA for the next expensive upgrade and full-storage overflow advice."""
    next_exp: NextExpensiveUpgrade | None = None
    block_heroes = hero_blocked or bool(profile.upgrading_heroes())
    eta_pool = (
        [u for u in unselected_candidates if u.entity_kind != "hero"]
        if block_heroes
        else list(unselected_candidates)
    )
    target = next(
        (u for u in eta_pool if u.cost > remaining_res.get(u.resource, 0)),
        eta_pool[0] if eta_pool else None,
    )
    if target is not None:
        avail = remaining_res.get(target.resource, 0)
        missing = max(0, target.cost - avail)
        rate = de_rate_per_hour if target.resource == "dark_elixir" else farm_rate_per_hour
        hours = round(missing / rate, 2) if missing > 0 else 0.0
        cap = profile.storages[target.resource].capacity
        next_exp = NextExpensiveUpgrade(
            entity_id=target.entity_id,
            display_name=target.display_name,
            from_level=target.from_level,
            to_level=target.to_level,
            cost=target.cost,
            resource=target.resource,
            available_after_plan=avail,
            missing_amount=missing,
            farm_rate_per_hour=rate,
            hours_to_afford=hours,
            storage_bottleneck=target.cost > cap,
        )

    full_storages: list[str] = []
    overflow_recs: list[OverflowRecommendation] = []
    wall_lim = gd.town_hall_limits[profile.town_hall_level].buildings.get("wall")
    wdef = gd.buildings["wall"]
    low_wall_lvl = next(
        (
            lvl
            for lvl in sorted(profile.walls)
            if wall_lim is not None and profile.walls[lvl] > 0 and lvl < wall_lim.max_level
        ),
        None,
    )

    for res in HV_RESOURCES:
        st = profile.storages[res]
        if st.fill_ratio < full_threshold:
            continue
        full_storages.append(res)
        fill_pct = round(st.fill_ratio * 100.0, 1)
        if res in ("gold", "elixir") and low_wall_lvl is not None:
            w_nxt = wdef.get_level(low_wall_lvl + 1)
            wall_cost = resolve_effective_cost(
                "wall",
                low_wall_lvl + 1,
                w_nxt.cost,
                price_overrides=price_overrides,
                discount_factor=discount_factor,
            )
            can_pay = res in (w_nxt.resource, w_nxt.alt_resource) and wall_cost > 0
            if can_pay:
                budget = max(0, remaining_res.get(res, 0))
                pieces = min(profile.walls[low_wall_lvl], budget // wall_cost)
                if profile.builders.free == 0:
                    action = (
                        f"Lager zu {fill_pct:.0f}% voll, aber kein freier Bauarbeiter — "
                        f"sobald ein Bauarbeiter frei wird, Überschuss in Wall "
                        f"({low_wall_lvl}→{low_wall_lvl + 1}, {wall_cost:,} pro Stück) "
                        f"investieren, damit nichts verfällt."
                    )
                elif pieces > 0:
                    res_label = "Gold" if res == "gold" else "Elixier"
                    action = (
                        f"Lager zu {fill_pct:.0f}% voll: {pieces}× Wall "
                        f"({low_wall_lvl}→{low_wall_lvl + 1}, je {wall_cost:,} {res_label}) "
                        f"aus dem Restbudget abbauen, damit beim Farmen kein Loot verfällt."
                    )
                else:
                    action = (
                        f"Lager zu {fill_pct:.0f}% voll: empfohlene Upgrades schaffen Platz; "
                        f"weiteren Überschuss anschließend in Wall stecken."
                    )
                overflow_recs.append(
                    OverflowRecommendation(
                        resource=res,
                        fill_percent=fill_pct,
                        action=action,
                        wall_pieces_possible=pieces,
                        wall_from_level=low_wall_lvl,
                        wall_to_level=low_wall_lvl + 1,
                        wall_unit_cost=wall_cost,
                    )
                )
                continue
        if res in ("gold", "elixir"):
            action = (
                f"Lager zu {fill_pct:.0f}% voll: alle Mauern sind bereits max — "
                f"nächstes reguläres Upgrade oder Rathaus starten."
            )
        elif profile.upgrading_heroes():
            busy_names = ", ".join(display_name(h) for h in profile.upgrading_heroes())
            action = (
                f"DE-Lager zu {fill_pct:.0f}% voll, aber {busy_names} ist bereits im Ausbau: "
                f"Überschuss im Laboratory für DE-Truppen/Zauber oder Supertruppen-Boost nutzen."
            )
        else:
            action = (
                f"DE-Lager zu {fill_pct:.0f}% voll: direkt einen freien Helden oder ein "
                f"DE-Labor-Upgrade starten, damit kein Dunkles Elixier verfällt."
            )
        overflow_recs.append(
            OverflowRecommendation(resource=res, fill_percent=fill_pct, action=action)
        )

    return ResourcePlan(
        farm_rate_gold_elixir_per_hour=farm_rate_per_hour,
        farm_rate_dark_elixir_per_hour=de_rate_per_hour,
        next_expensive_upgrade=next_exp,
        full_storages=tuple(full_storages),
        overflow_recommendations=tuple(overflow_recs),
    )
