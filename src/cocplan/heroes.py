"""Hero battle lineup, in-place substitution, and real plan-step roles from attack_plan.toml."""

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from cocdata import GameData, display_name, load_game_data
from cocplan.meta import DEFAULT_META_TOML
from cocplan.plan_check import (
    DEFAULT_ATTACK_PLAN_PATH,
    ParsedAttackPlan,
    PlanStep,
    load_attack_plans,
)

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


def _find_plan_for_archetype(
    plans: Mapping[str, ParsedAttackPlan],
    arch_key: str,
) -> ParsedAttackPlan | None:
    if arch_key in plans:
        return plans[arch_key]
    if arch_key == "zap_dragons" and "dragons" in plans:
        return plans["dragons"]
    if arch_key == "dragons" and "zap_dragons" in plans:
        return plans["zap_dragons"]
    return None


@dataclass(frozen=True, slots=True)
class HeroAssignment:
    """One hero in the battle lineup with its real steps from ``config/attack_plan.toml``."""

    hero_id: str
    slot: int
    is_substitute: bool
    replaced_hero: str | None
    level: int | None
    steps: tuple[PlanStep, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "hero_id": self.hero_id,
            "slot": self.slot,
            "is_substitute": self.is_substitute,
            "replaced_hero": self.replaced_hero,
            "level": self.level,
            "steps": [
                {"action": s.action, "points": list(s.points), "at_s": s.at_s} for s in self.steps
            ],
        }


@dataclass(frozen=True, slots=True)
class HeroLineupPlan:
    """Complete hero battle lineup, plan steps, and warnings (``cocplan.heroes/1``)."""

    town_hall: int
    archetype: str
    hero_slots: int
    slots_verified: bool
    busy: tuple[str, ...]
    lineup: tuple[str, ...]
    assignments: tuple[HeroAssignment, ...]
    benched: tuple[str, ...]
    plan_file: str | None = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": HEROES_SCHEMA_VERSION,
            "town_hall": self.town_hall,
            "archetype": self.archetype,
            "hero_slots": self.hero_slots,
            "slots_verified": self.slots_verified,
            "plan_file": self.plan_file,
            "busy": list(self.busy),
            "lineup": list(self.lineup),
            "warnings": list(self.warnings),
            "assignments": [a.to_dict() for a in self.assignments],
            "benched": list(self.benched),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def plan_hero_lineup(
    archetype: str,
    th: int,
    available: Mapping[str, bool] | None = None,
    levels: Mapping[str, int] | None = None,
    *,
    plan_path: str | Path | None = DEFAULT_ATTACK_PLAN_PATH,
    game_data: GameData | None = None,
) -> HeroLineupPlan:
    """Select battle heroes (substitutes keep replaced slot position) and load plan steps."""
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
    primary_slots = primary_unlocked[:slots]
    sub_order = {h: idx for idx, h in enumerate(subs_cfg)}

    busy_heroes: list[str] = [h for h in primary_unlocked if not avail_map.get(h, True)]
    ready_subs_ranked: list[tuple[int, int, str]] = []
    for hid in sorted(unlocked - set(primary_slots)):
        if avail_map.get(hid, True):
            ready_subs_ranked.append((-lvl_map.get(hid, 0), sub_order.get(hid, 99), hid))
        elif hid not in busy_heroes:
            busy_heroes.append(hid)
    ready_subs_ranked.sort(key=lambda x: (x[0], x[1], x[2]))
    sub_pool = [h for _, _, h in ready_subs_ranked]

    # Build lineup IN PLACE: a substitute takes the exact position of the busy hero it replaces.
    lineup_entries: list[tuple[str, bool, str | None]] = []
    for prim_h in primary_slots:
        if avail_map.get(prim_h, True):
            lineup_entries.append((prim_h, False, None))
        elif sub_pool:
            sub_h = sub_pool.pop(0)
            lineup_entries.append((sub_h, True, prim_h))

    # Fill any remaining empty slots (e.g. TH13+ where archetype lists 3 primaries for 4 slots).
    while len(lineup_entries) < slots and sub_pool:
        sub_h = sub_pool.pop(0)
        lineup_entries.append((sub_h, False, None))

    chosen = [h for h, _, _ in lineup_entries]
    benched = list(sub_pool)

    warnings: list[str] = []
    matched_plan: ParsedAttackPlan | None = None
    plan_file_str: str | None = None
    if plan_path is not None:
        p = Path(plan_path)
        plan_file_str = str(plan_path)
        if p.is_file():
            all_plans = load_attack_plans(p)
            matched_plan = _find_plan_for_archetype(all_plans, arch_key)
            if matched_plan is None:
                warnings.append(
                    f"Plan '{arch_key}' nicht in {plan_path} gefunden "
                    f"(vorhanden: {', '.join(sorted(all_plans)) or 'keine'})."
                )
        else:
            warnings.append(f"Angriffsplan-Datei nicht gefunden: {plan_path}")

    assignments: list[HeroAssignment] = []
    for slot_idx, (hid, is_sub, replaced) in enumerate(lineup_entries, start=1):
        h_steps = matched_plan.hero_steps(hid) if matched_plan is not None else ()
        if matched_plan is not None and not h_steps:
            pronoun = "sie" if hid in ("archer_queen", "royal_champion") else "er"
            warnings.append(
                f"{hid} hat keinen Schritt im Plan {matched_plan.name}: "
                f"{pronoun} würde im Kampf nicht gesetzt"
            )
        assignments.append(
            HeroAssignment(
                hero_id=hid,
                slot=slot_idx,
                is_substitute=is_sub,
                replaced_hero=replaced,
                level=lvl_map.get(hid),
                steps=h_steps,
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
        plan_file=plan_file_str,
        warnings=tuple(warnings),
    )


def hero_lineup(
    archetype: str,
    th: int,
    available: Mapping[str, bool] | None = None,
    levels: Mapping[str, int] | None = None,
    *,
    plan_path: str | Path | None = DEFAULT_ATTACK_PLAN_PATH,
    game_data: GameData | None = None,
) -> list[str]:
    """Return ordered battle hero IDs (substitutes keep replaced hero's position)."""
    return list(
        plan_hero_lineup(
            archetype,
            th,
            available=available,
            levels=levels,
            plan_path=plan_path,
            game_data=game_data,
        ).lineup
    )


def _fmt_step(step: PlanStep) -> str:
    pts = f" points={list(step.points)}" if step.points else ""
    at = f" at_s={step.at_s:g}" if step.at_s else " at_s=0"
    return f"{step.action}{pts}{at}"


def format_hero_lineup_de(plan: HeroLineupPlan) -> str:
    """Render ``HeroLineupPlan`` with real plan steps and missing-step warnings."""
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
    else:
        lines.append("")
        for a in plan.assignments:
            lvl_txt = f" L{a.level}" if a.level is not None else ""
            sub_txt = (
                f" [Ersatz für {_safe_display(a.replaced_hero)}]"
                if a.is_substitute and a.replaced_hero
                else (" [Ersatz]" if a.is_substitute else "")
            )
            step_txt = (
                " | ".join(_fmt_step(s) for s in a.steps)
                if a.steps
                else "(kein Schritt im Angriffsplan)"
            )
            lines.append(
                f"  {a.slot}. {_safe_display(a.hero_id)} ({a.hero_id}){lvl_txt}{sub_txt}\n"
                f"     Plan-Schritte: {step_txt}"
            )

    if plan.warnings:
        lines.extend(["", "Warnungen:"])
        lines.extend(f"  - {w}" for w in plan.warnings)

    if plan.benched:
        lines.extend(["", "Auf der Bank: " + ", ".join(_safe_display(h) for h in plan.benched)])
    return "\n".join(lines)
