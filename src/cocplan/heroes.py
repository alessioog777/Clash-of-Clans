"""Hero battle lineup and substitute selection per Town Hall and attack archetype."""

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from cocdata import GameData, display_name, load_game_data
from cocplan.meta import DEFAULT_META_TOML

__all__ = [
    "FALLBACK_HERO_SLOTS",
    "HEROES_SCHEMA_VERSION",
    "HeroAssignment",
    "HeroLineupPlan",
    "format_hero_lineup_de",
    "hero_lineup",
    "hero_slots_for_th",
    "plan_hero_lineup",
    "supported_archetypes",
]

HEROES_SCHEMA_VERSION = "cocplan.heroes/1"

# Fallback table used only when ``cocdata`` has no ``hero_slots`` entry (verified=False).
FALLBACK_HERO_SLOTS: dict[int, tuple[int, bool]] = {
    7: (1, False),
    8: (1, False),
    9: (2, False),
    10: (2, False),
    11: (3, False),
    12: (3, False),
    13: (4, False),
    14: (4, False),
    15: (4, False),
    16: (4, False),
    17: (4, False),
    18: (4, False),
    19: (4, False),
}

# Attack-plan step & ability guidance per hero (with optional archetype overrides).
_DEFAULT_HERO_ROLES: dict[str, tuple[str, str, str]] = {
    "barbarian_king": (
        "funnel_edge",
        "ability_at_18s",
        "Funnel outer corner and tank edge defenses",
    ),
    "archer_queen": (
        "funnel_edge",
        "ability_at_12s",
        "Funnel corner / snipe Air Defense with Giant Arrow",
    ),
    "grand_warden": (
        "deploy_with_main",
        "ability_at_22s",
        "Follow main army and trigger Eternal Tome into core",
    ),
    "minion_prince": (
        "deploy_with_main",
        "ability_at_25s",
        "Air support behind main push, Dark Orb into core",
    ),
    "royal_champion": (
        "flank_cleanup",
        "ability_at_35s",
        "Flank backend defenses after core push starts",
    ),
    "dragon_duke": (
        "deploy_with_main",
        "ability_at_24s",
        "Frontline air tanking alongside main push",
    ),
}

_ARCHETYPE_ROLE_OVERRIDES: dict[str, dict[str, tuple[str, str, str]]] = {
    "dragons": {
        "grand_warden": (
            "deploy_with_dragons",
            "ability_at_22s",
            "Air mode behind dragons, trigger Eternal Tome over core",
        ),
        "minion_prince": (
            "deploy_with_dragons",
            "ability_at_25s",
            "Air push with dragons, trigger Dark Orb across core",
        ),
        "dragon_duke": (
            "deploy_with_dragons",
            "ability_at_24s",
            "Lead air push alongside dragons",
        ),
        "archer_queen": (
            "funnel_edge",
            "ability_at_12s",
            "Funnel edge / Giant Arrow across Air Defenses (replaces King on edge)",
        ),
    },
    "zap_dragons": {
        "grand_warden": (
            "deploy_with_dragons",
            "ability_at_22s",
            "Air mode behind dragons, trigger Eternal Tome over core",
        ),
        "minion_prince": (
            "deploy_with_dragons",
            "ability_at_25s",
            "Air push with dragons, trigger Dark Orb across core",
        ),
        "archer_queen": (
            "funnel_edge",
            "ability_at_12s",
            "Funnel edge / Giant Arrow across Air Defenses (replaces King on edge)",
        ),
    },
    "hydra": {
        "grand_warden": (
            "deploy_with_dragons",
            "ability_at_16s",
            "Air mode with Dragons, Dragon Riders, and Battle Blimp under Tome",
        ),
        "minion_prince": (
            "deploy_with_dragons",
            "ability_at_24s",
            "Air support with Hydra push",
        ),
    },
    "hybrid": {
        "archer_queen": (
            "queen_charge",
            "ability_on_low_hp",
            "Lead Queen Charge with Healers to create pathing",
        ),
        "grand_warden": (
            "deploy_with_hybrid",
            "ability_at_24s",
            "Ground mode with Miners & Hog Riders through core",
        ),
    },
    "root_riders": {
        "grand_warden": (
            "deploy_with_root_riders",
            "ability_at_20s",
            "Ground mode with Root Riders & Valkyries into core",
        ),
    },
    "pekka": {
        "grand_warden": (
            "deploy_with_pekka",
            "ability_at_22s",
            "Ground mode with P.E.K.K.A smash into core",
        ),
    },
    "lavaloon": {
        "grand_warden": (
            "deploy_with_balloons",
            "ability_at_20s",
            "Air mode behind Lava Hounds & Balloons into core",
        ),
        "minion_prince": (
            "deploy_with_balloons",
            "ability_at_24s",
            "Air support behind Balloons",
        ),
    },
}


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


@lru_cache(maxsize=4)
def _load_archetypes(
    path: Path = DEFAULT_META_TOML,
) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    arch_sec = raw.get("archetypes", {})
    out: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
    for name, cfg in arch_sec.items():
        prim = tuple(str(h) for h in cfg.get("heroes", ()))
        subs = tuple(str(h) for h in cfg.get("substitutes", ()))
        out[str(name).strip().lower()] = (prim, subs)
    return out


def supported_archetypes() -> tuple[str, ...]:
    """Return sorted archetype names configured in ``meta.toml``."""
    return tuple(sorted(_load_archetypes()))


def hero_slots_for_th(town_hall: int, game_data: GameData | None = None) -> tuple[int, bool]:
    """Return ``(slots, verified)`` from ``cocdata`` Hero Hall or fallback table."""
    gd = load_game_data() if game_data is None else game_data
    if type(town_hall) is not int or town_hall not in gd.town_hall_limits:
        raise ValueError(f"th={town_hall!r} is not in cocdata")
    hh_lim = gd.town_hall_limits[town_hall].buildings.get("hero_hall")
    if hh_lim is not None and hh_lim.max_level > 0 and "hero_hall" in gd.buildings:
        slots = gd.buildings["hero_hall"].get_level(hh_lim.max_level).hero_slots
        if slots is not None:
            return int(slots), True
    if town_hall in FALLBACK_HERO_SLOTS:
        return FALLBACK_HERO_SLOTS[town_hall]
    return 0, False


@dataclass(frozen=True, slots=True)
class HeroAssignment:
    """One hero selected for the battle lineup with its attack-plan role."""

    hero_id: str
    slot: int
    is_substitute: bool
    replaced_hero: str | None
    level: int | None
    plan_step: str
    ability_hint: str
    role_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "hero_id": self.hero_id,
            "slot": self.slot,
            "is_substitute": self.is_substitute,
            "replaced_hero": self.replaced_hero,
            "level": self.level,
            "plan_step": self.plan_step,
            "ability_hint": self.ability_hint,
            "role_note": self.role_note,
        }


@dataclass(frozen=True, slots=True)
class HeroLineupPlan:
    """Complete hero battle lineup and substitute plan (``cocplan.heroes/1``)."""

    town_hall: int
    archetype: str
    hero_slots: int
    slots_verified: bool
    busy: tuple[str, ...]
    lineup: tuple[str, ...]
    assignments: tuple[HeroAssignment, ...]
    benched: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": HEROES_SCHEMA_VERSION,
            "town_hall": self.town_hall,
            "archetype": self.archetype,
            "hero_slots": self.hero_slots,
            "slots_verified": self.slots_verified,
            "busy": list(self.busy),
            "lineup": list(self.lineup),
            "assignments": [a.to_dict() for a in self.assignments],
            "benched": list(self.benched),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def _hero_role_for(archetype: str, hero_id: str) -> tuple[str, str, str]:
    arch_map = _ARCHETYPE_ROLE_OVERRIDES.get(archetype, {})
    if hero_id in arch_map:
        return arch_map[hero_id]
    return _DEFAULT_HERO_ROLES.get(
        hero_id, ("deploy_with_main", "ability_on_core", "Support main push")
    )


def plan_hero_lineup(
    archetype: str,
    th: int,
    available: Mapping[str, bool] | None = None,
    levels: Mapping[str, int] | None = None,
    *,
    game_data: GameData | None = None,
) -> HeroLineupPlan:
    """Select battle heroes, substitutes, and attack-plan roles for ``archetype`` at ``th``."""
    if not isinstance(archetype, str) or not archetype.strip():
        raise ValueError(f"archetype must be a non-empty string, got {archetype!r}")
    arch_key = archetype.strip().lower().replace(" ", "_").replace("-", "_")
    archetypes = _load_archetypes()
    if arch_key not in archetypes:
        avail = ", ".join(sorted(archetypes))
        raise ValueError(f"Unknown archetype {archetype!r}; supported: {avail}")

    gd = load_game_data() if game_data is None else game_data
    slots, verified = hero_slots_for_th(th, gd)
    limits = gd.town_hall_limits[th]
    unlocked = {hid for hid, lim in limits.heroes.items() if lim.max_count > 0}

    avail_map: dict[str, bool] = {}
    if available is not None:
        for hid, flag in available.items():
            if hid not in gd.heroes:
                raise ValueError(f"available contains unknown hero {hid!r}")
            if type(flag) is not bool:
                raise ValueError(f"available[{hid!r}] must be bool, got {flag!r}")
            avail_map[hid] = flag

    lvl_map: dict[str, int] = {}
    if levels is not None:
        for hid, lvl in levels.items():
            if hid not in gd.heroes:
                raise ValueError(f"levels contains unknown hero {hid!r}")
            if type(lvl) is not int or lvl < 0:
                raise ValueError(f"levels[{hid!r}] must be int >= 0, got {lvl!r}")
            lvl_map[hid] = lvl

    primary_cfg, subs_cfg = archetypes[arch_key]
    primary_unlocked = [h for h in primary_cfg if h in unlocked]
    primary_set = set(primary_unlocked[:slots])

    # Build candidate ranking:
    # - Tier 0: primary archetype heroes in configured order.
    # - Tier 1: substitute heroes (tie-broken by higher level first, then configured order).
    sub_order = {h: idx for idx, h in enumerate(subs_cfg)}
    busy_heroes: list[str] = []
    ready_primary: list[tuple[int, str]] = []
    ready_subs: list[tuple[int, int, str]] = []

    for idx, hid in enumerate(primary_unlocked):
        if avail_map.get(hid, True):
            ready_primary.append((idx, hid))
        else:
            busy_heroes.append(hid)

    for hid in sorted(unlocked - set(primary_unlocked)):
        if avail_map.get(hid, True):
            ready_subs.append((-lvl_map.get(hid, 0), sub_order.get(hid, 99), hid))
        else:
            busy_heroes.append(hid)

    ready_primary.sort(key=lambda x: x[0])
    ready_subs.sort(key=lambda x: (x[0], x[1], x[2]))

    ordered_ready = [h for _, h in ready_primary] + [h for _, _, h in ready_subs]
    chosen = ordered_ready[:slots]
    benched = ordered_ready[slots:]

    missing_primaries = [h for h in primary_unlocked[:slots] if h not in chosen]
    sub_queue = list(missing_primaries)
    assignments: list[HeroAssignment] = []
    for slot_idx, hid in enumerate(chosen, start=1):
        is_sub = hid not in primary_set
        replaced = sub_queue.pop(0) if (is_sub and sub_queue) else None
        plan_step, ability_hint, role_note = _hero_role_for(arch_key, hid)
        assignments.append(
            HeroAssignment(
                hero_id=hid,
                slot=slot_idx,
                is_substitute=is_sub,
                replaced_hero=replaced,
                level=lvl_map.get(hid),
                plan_step=plan_step,
                ability_hint=ability_hint,
                role_note=role_note,
            )
        )

    return HeroLineupPlan(
        town_hall=th,
        archetype=arch_key,
        hero_slots=slots,
        slots_verified=verified,
        busy=tuple(busy_heroes),
        lineup=tuple(chosen),
        assignments=tuple(assignments),
        benched=tuple(benched),
    )


def hero_lineup(
    archetype: str,
    th: int,
    available: Mapping[str, bool] | None = None,
    levels: Mapping[str, int] | None = None,
    *,
    game_data: GameData | None = None,
) -> list[str]:
    """Return ordered battle hero IDs (up to TH slots) for ``archetype``."""
    return list(
        plan_hero_lineup(
            archetype, th, available=available, levels=levels, game_data=game_data
        ).lineup
    )


def format_hero_lineup_de(plan: HeroLineupPlan) -> str:
    """Render ``HeroLineupPlan`` as a readable German summary."""
    slot_note = "" if plan.slots_verified else " (Fallback, verified=false)"
    lines: list[str] = [
        f"=== Helden-Aufstellung Rathaus {plan.town_hall} "
        f"({plan.archetype}, {len(plan.lineup)}/{plan.hero_slots} Plätze{slot_note}) ===",
    ]
    if plan.busy:
        lines.append(
            "Im Ausbau (nicht verfügbar): " + ", ".join(_safe_display(h) for h in plan.busy)
        )
    else:
        lines.append("Im Ausbau (nicht verfügbar): keine")

    if not plan.assignments:
        lines.append("Keine einsatzbereiten Helden verfügbar.")
        return "\n".join(lines)

    lines.append("")
    for a in plan.assignments:
        lvl_txt = f" L{a.level}" if a.level is not None else ""
        sub_txt = (
            f" [Ersatz für {_safe_display(a.replaced_hero)}]"
            if a.is_substitute and a.replaced_hero
            else (" [Ersatz]" if a.is_substitute else "")
        )
        lines.append(
            f"  {a.slot}. {_safe_display(a.hero_id)} ({a.hero_id}){lvl_txt}{sub_txt}\n"
            f"     Plan-Schritt: {a.plan_step} | Fähigkeit: {a.ability_hint} — {a.role_note}"
        )

    if plan.benched:
        lines.extend(["", "Auf der Bank: " + ", ".join(_safe_display(h) for h in plan.benched)])
    return "\n".join(lines)
