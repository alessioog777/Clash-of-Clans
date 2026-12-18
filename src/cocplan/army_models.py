"""Data models and boundary validation for cocplan.choose_army."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from cocdata import GameData, TroopType

ArmyMode = Literal["farm", "war"]
VALID_ARMY_MODES: frozenset[str] = frozenset({"farm", "war"})


@dataclass(frozen=True, slots=True)
class ArmyCandidateSummary:
    """Summary of an evaluated alternative army candidate."""

    army_id: str
    name: str
    score: float
    is_fallback: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ArmyChoice:
    """Selected army loadout with score, explanation, and ranked alternatives."""

    army_id: str
    name: str
    mode: ArmyMode
    composition: dict[str, int]
    spells: dict[str, int]
    siege: str | None
    heroes: tuple[str, ...]
    equipment: dict[str, tuple[str, ...]]
    score: float
    reason: str
    is_fallback: bool
    alternatives: tuple[ArmyCandidateSummary, ...]


def validate_army_inputs(
    mode: ArmyMode,
    town_hall: int,
    unlocked: Mapping[str, int],
    camp_capacity: int,
    spell_capacity: int,
    siege_available: bool,
    heroes_available: Mapping[str, bool],
    gd: GameData,
) -> None:
    """Strictly validate boundary inputs for ``choose_army``."""
    if mode not in VALID_ARMY_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")
    if type(town_hall) is not int or town_hall not in gd.town_hall_limits:
        raise ValueError(f"Unsupported town_hall: {town_hall!r}")
    if not isinstance(unlocked, Mapping):
        raise ValueError("unlocked must be a mapping of entity_id -> level")
    for k, v in unlocked.items():
        if not isinstance(k, str) or not k:
            raise ValueError(f"unlocked key must be non-empty str, got {k!r}")
        if type(v) is not int or v < 0:
            raise ValueError(f"unlocked[{k!r}] must be a non-negative int, got {v!r}")
    if type(camp_capacity) is not int or camp_capacity < 1:
        raise ValueError(f"camp_capacity must be an int >= 1, got {camp_capacity!r}")
    if type(spell_capacity) is not int or spell_capacity < 0:
        raise ValueError(f"spell_capacity must be an int >= 0, got {spell_capacity!r}")
    if type(siege_available) is not bool:
        raise ValueError(f"siege_available must be a bool, got {siege_available!r}")
    if not isinstance(heroes_available, Mapping):
        raise ValueError("heroes_available must be a mapping of hero_id -> bool")
    for hk, hv in heroes_available.items():
        if type(hv) is not bool:
            raise ValueError(f"heroes_available[{hk!r}] must be a bool, got {hv!r}")


def effective_troop_level(
    troop: TroopType,
    town_hall: int,
    unlocked: Mapping[str, int],
) -> int:
    """Return effective unlocked level (0 if locked), handling Super Troop boost rules."""
    if troop.is_super:
        if town_hall < 11 or troop.base_troop is None or troop.min_base_level is None:
            return 0
        direct = unlocked.get(troop.id, 0)
        base_lvl = unlocked.get(troop.base_troop, 0)
        lvl = max(direct, base_lvl)
        return lvl if lvl >= troop.min_base_level else 0
    return unlocked.get(troop.id, 0)


def max_lab_for_th(th: int, gd: GameData) -> int:
    lim = gd.town_hall_limits[th].buildings.get("laboratory")
    return 0 if lim is None else lim.max_level


def max_hero_slots_for_th(th: int, gd: GameData) -> int:
    hh_lim = gd.town_hall_limits[th].buildings.get("hero_hall")
    if hh_lim is None or hh_lim.max_level == 0:
        return 0
    hh_lvl = gd.buildings["hero_hall"].get_level(hh_lim.max_level)
    return hh_lvl.hero_slots if hh_lvl.hero_slots is not None else 4


def troop_max_level_for_th(troop: TroopType, th: int, gd: GameData) -> int:
    if troop.is_super and troop.base_troop is not None:
        return troop_max_level_for_th(gd.troops[troop.base_troop], th, gd)
    max_lab = max_lab_for_th(th, gd)
    allowed = [lvl.level for lvl in troop.levels if lvl.laboratory_required <= max_lab]
    return max(allowed) if allowed else troop.levels[0].level


def spell_max_level_for_th(spell_id: str, th: int, gd: GameData) -> int:
    spell = gd.spells[spell_id]
    max_lab = max_lab_for_th(th, gd)
    allowed = [lvl.level for lvl in spell.levels if lvl.laboratory_required <= max_lab]
    return max(allowed) if allowed else 1


def adapt_troops_to_capacity(
    preset: Mapping[str, int],
    camp_capacity: int,
    gd: GameData,
) -> dict[str, int]:
    """Scale and fill troop counts deterministically to fit ``camp_capacity``."""
    preset_space = sum(gd.troops[tid].housing_space * cnt for tid, cnt in preset.items())
    if preset_space <= 0:
        return {}
    scale = camp_capacity / preset_space

    ordered = sorted(
        preset.items(),
        key=lambda kv: (
            -gd.troops[kv[0]].housing_space * kv[1],
            -gd.troops[kv[0]].housing_space,
            kv[0],
        ),
    )
    comp: dict[str, int] = {}
    used = 0
    for tid, cnt in ordered:
        hs = gd.troops[tid].housing_space
        target = max(1, int(cnt * scale))
        while target > 0 and used + target * hs > camp_capacity:
            target -= 1
        if target > 0:
            comp[tid] = target
            used += target * hs

    fill_order = [ordered[0][0]] + sorted(
        [tid for tid, _ in ordered[1:]],
        key=lambda tid: (gd.troops[tid].housing_space, tid),
    )
    changed = True
    while changed and used < camp_capacity:
        changed = False
        for tid in fill_order:
            hs = gd.troops[tid].housing_space
            if used + hs <= camp_capacity:
                comp[tid] = comp.get(tid, 0) + 1
                used += hs
                changed = True
                break
    return {tid: cnt for tid, cnt in sorted(comp.items()) if cnt > 0}


def adapt_spells_to_capacity(
    preset_spells: Mapping[str, int],
    spell_capacity: int,
    unlocked: Mapping[str, int],
    gd: GameData,
) -> dict[str, int]:
    """Keep unlocked spells and scale/fill up to ``spell_capacity``."""
    if spell_capacity <= 0:
        return {}
    eligible = {
        sid: cnt
        for sid, cnt in preset_spells.items()
        if sid in gd.spells and unlocked.get(sid, 0) >= 1
    }
    if not eligible:
        unlocked_spells = [sid for sid in sorted(gd.spells) if unlocked.get(sid, 0) >= 1]
        if not unlocked_spells:
            return {}
        best = max(
            unlocked_spells, key=lambda sid: (unlocked[sid], -gd.spells[sid].housing_space, sid)
        )
        eligible = {best: max(1, spell_capacity // gd.spells[best].housing_space)}

    preset_space = sum(gd.spells[sid].housing_space * cnt for sid, cnt in eligible.items())
    scale = spell_capacity / max(1, preset_space)
    ordered = sorted(
        eligible.items(),
        key=lambda kv: (
            -gd.spells[kv[0]].housing_space * kv[1],
            gd.spells[kv[0]].housing_space,
            kv[0],
        ),
    )
    chosen: dict[str, int] = {}
    used = 0
    for sid, cnt in ordered:
        hs = gd.spells[sid].housing_space
        target = max(1, int(cnt * scale))
        while target > 0 and used + target * hs > spell_capacity:
            target -= 1
        if target > 0:
            chosen[sid] = target
            used += target * hs

    fill_order = [ordered[0][0]] + sorted(
        [sid for sid, _ in ordered[1:]],
        key=lambda sid: (gd.spells[sid].housing_space, sid),
    )
    changed = True
    while changed and used < spell_capacity:
        changed = False
        for sid in fill_order:
            hs = gd.spells[sid].housing_space
            if used + hs <= spell_capacity:
                chosen[sid] = chosen.get(sid, 0) + 1
                used += hs
                changed = True
                break
    return {sid: cnt for sid, cnt in sorted(chosen.items()) if cnt > 0}


def select_siege(
    preferred: str | None,
    siege_available: bool,
    unlocked: Mapping[str, int],
    gd: GameData,
) -> str | None:
    if not siege_available:
        return None
    if preferred is not None and preferred in gd.siege_machines and unlocked.get(preferred, 0) >= 1:
        return preferred
    unlocked_sieges = [sid for sid in sorted(gd.siege_machines) if unlocked.get(sid, 0) >= 1]
    if not unlocked_sieges:
        return None
    return max(unlocked_sieges, key=lambda sid: (unlocked[sid], sid))


def select_heroes_and_equipment(
    preset_heroes: Mapping[str, tuple[str, ...]],
    town_hall: int,
    unlocked: Mapping[str, int],
    heroes_available: Mapping[str, bool],
    gd: GameData,
) -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]]:
    max_slots = max_hero_slots_for_th(town_hall, gd)
    if max_slots <= 0:
        return (), {}
    avail_unlocked = [
        hid
        for hid in sorted(gd.heroes)
        if unlocked.get(hid, 0) >= 1 and heroes_available.get(hid, False)
    ]
    if not avail_unlocked:
        return (), {}

    chosen_heroes: list[str] = []
    for hid in preset_heroes:
        if hid in avail_unlocked and hid not in chosen_heroes and len(chosen_heroes) < max_slots:
            chosen_heroes.append(hid)
    for hid in sorted(
        [h for h in avail_unlocked if h not in chosen_heroes], key=lambda h: (-unlocked[h], h)
    ):
        if len(chosen_heroes) >= max_slots:
            break
        chosen_heroes.append(hid)

    equipment: dict[str, tuple[str, ...]] = {}
    for hid in chosen_heroes:
        hero_eqs: list[str] = []
        for eq_id in preset_heroes.get(hid, ()):
            if (
                eq_id in gd.hero_equipment
                and gd.hero_equipment[eq_id].hero_id == hid
                and unlocked.get(eq_id, 0) >= 1
                and eq_id not in hero_eqs
            ):
                hero_eqs.append(eq_id)
            if len(hero_eqs) == 2:
                break
        if len(hero_eqs) < 2:
            extras = sorted(
                [
                    eq_id
                    for eq_id, eq in gd.hero_equipment.items()
                    if eq.hero_id == hid and unlocked.get(eq_id, 0) >= 1 and eq_id not in hero_eqs
                ],
                key=lambda eq_id: (-unlocked[eq_id], eq_id),
            )
            for eq_id in extras:
                hero_eqs.append(eq_id)
                if len(hero_eqs) == 2:
                    break
        equipment[hid] = tuple(hero_eqs)
    return tuple(chosen_heroes), equipment
