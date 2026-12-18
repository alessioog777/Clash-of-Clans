"""Pure army selection engine powered by cocdata and community army_meta presets.

Capacity adaptation ("fill") rules (deterministic):
1. Troop scaling: multiply each preset troop count by ``camp_capacity / preset_space``
   (floor), preserving at least 1 copy of each preset troop that fits.
2. Troop trimming: if total space still exceeds ``camp_capacity``, decrement counts
   until total space <= ``camp_capacity``.
3. Troop filling: while leftover space remains, add copies of the primary troop(s)
   (highest housing share in the preset) first, then smaller-space troops from the
   same preset, until no troop in the composition fits the remaining space.
4. Spell scaling & filling: keep only unlocked spells from the preset, scale
   proportionally to ``spell_capacity``, then fill leftover spell space with the
   primary unlocked spell in the preset (or highest-level unlocked spell if none).
5. Heroes & equipment: include only unlocked AND available heroes (capped by Hero
   Hall battle slots, substituting available unlocked heroes when a preset hero is
   busy). Per hero, pick up to 2 unlocked equipments (preset first, then highest lvl).
6. Fallback: if no ``army_meta.json`` preset has all required troops unlocked, build
   a deterministic mass-troop army from the strongest unlocked troops and explain why.
"""

from collections.abc import Mapping
from functools import lru_cache

from cocdata import ArmyMetaComposition, GameData, load_game_data
from cocplan.army_models import (
    ArmyCandidateSummary,
    ArmyChoice,
    ArmyMode,
    adapt_spells_to_capacity,
    adapt_troops_to_capacity,
    effective_troop_level,
    max_hero_slots_for_th,
    select_heroes_and_equipment,
    select_siege,
    spell_max_level_for_th,
    troop_max_level_for_th,
    validate_army_inputs,
)

__all__ = ["ArmyCandidateSummary", "ArmyChoice", "ArmyMode", "choose_army"]

_FAST_FARM_TROOPS: frozenset[str] = frozenset(
    {"sneaky_goblin", "super_barbarian", "baby_dragon", "goblin", "barbarian", "dragon"}
)


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _evaluate_candidate(
    army: ArmyMetaComposition,
    mode: ArmyMode,
    town_hall: int,
    unlocked: Mapping[str, int],
    camp_capacity: int,
    spell_capacity: int,
    siege_available: bool,
    heroes_available: Mapping[str, bool],
    gd: GameData,
) -> ArmyChoice | ArmyCandidateSummary:
    missing = [
        tid
        for tid in army.troops
        if tid not in gd.troops or effective_troop_level(gd.troops[tid], town_hall, unlocked) <= 0
    ]
    if missing:
        return ArmyCandidateSummary(
            army.id,
            army.name,
            -1.0,
            False,
            f"Skipped: locked troop(s) {', '.join(sorted(missing))}.",
        )
    comp = adapt_troops_to_capacity(army.troops, camp_capacity, gd)
    if not comp:
        return ArmyCandidateSummary(
            army.id,
            army.name,
            -1.0,
            False,
            f"Skipped: troop footprints do not fit camp_capacity={camp_capacity}.",
        )
    spells = adapt_spells_to_capacity(army.spells, spell_capacity, unlocked, gd)
    siege = select_siege(army.siege_machine, siege_available, unlocked, gd)
    heroes, equipment = select_heroes_and_equipment(
        army.heroes, town_hall, unlocked, heroes_available, gd
    )

    used_space = sum(gd.troops[tid].housing_space * cnt for tid, cnt in comp.items())
    troop_ratio_sum = 0.0
    underlevel_penalty = 0.0
    for tid, cnt in comp.items():
        troop = gd.troops[tid]
        share = (troop.housing_space * cnt) / max(1, used_space)
        eff_lvl = effective_troop_level(troop, town_hall, unlocked)
        max_lvl = troop_max_level_for_th(troop, town_hall, gd)
        ratio = min(1.0, eff_lvl / max(1, max_lvl))
        troop_ratio_sum += share * ratio
        if share >= 0.15 and ratio < 0.75:
            underlevel_penalty += 35.0 * share * ((0.75 - ratio) / 0.75)

    if spell_capacity > 0 and spells:
        used_sp = sum(gd.spells[sid].housing_space * cnt for sid, cnt in spells.items())
        sp_ratio = sum(
            (gd.spells[sid].housing_space * cnt / max(1, used_sp))
            * min(1.0, unlocked.get(sid, 0) / max(1, spell_max_level_for_th(sid, town_hall, gd)))
            for sid, cnt in spells.items()
        )
        matched_sp = sum(1 for sid in spells if sid in army.spells) / max(1, len(army.spells))
        spell_score = 100.0 * (0.7 * sp_ratio + 0.3 * matched_sp)
    else:
        spell_score = 100.0 if spell_capacity == 0 else 40.0

    th_heroes = gd.town_hall_limits[town_hall].heroes
    max_slots = max(1, max_hero_slots_for_th(town_hall, gd))
    if heroes:
        h_ratio = sum(
            min(1.0, unlocked.get(h, 0) / max(1, th_heroes[h].max_level))
            for h in heroes
            if h in th_heroes and th_heroes[h].max_level > 0
        ) / len(heroes)
        eq_ratio = min(1.0, sum(len(eqs) for eqs in equipment.values()) / (2 * len(heroes)))
        hero_score = 100.0 * (len(heroes) / max_slots) * (0.7 * h_ratio + 0.3 * eq_ratio)
    else:
        hero_score = 0.0

    th_match = max(0.0, 100.0 - 15.0 * max(0, town_hall - army.town_hall_level))
    fill_util = 100.0 * (used_space / camp_capacity)

    if mode == "farm":
        fast_share = sum(
            gd.troops[tid].housing_space * cnt
            for tid, cnt in comp.items()
            if tid in _FAST_FARM_TROOPS
        ) / max(1, used_space)
        simplicity = 100.0 * (0.65 * fast_share + 0.35 * max(0.0, 1.0 - (len(comp) - 1) / 6.0))
        score = (
            0.40 * (100.0 * troop_ratio_sum)
            + 0.25 * simplicity
            + 0.15 * th_match
            + 0.10 * spell_score
            + 0.05 * hero_score
            + 0.05 * fill_util
            - underlevel_penalty
        )
    else:
        siege_bonus = (
            100.0
            if (siege is not None and siege == army.siege_machine)
            else (70.0 if siege is not None else (100.0 if not siege_available else 20.0))
        )
        score = (
            0.38 * (100.0 * troop_ratio_sum)
            + 0.22 * hero_score
            + 0.15 * spell_score
            + 0.12 * th_match
            + 0.08 * siege_bonus
            + 0.05 * fill_util
            - underlevel_penalty
        )

    score = round(max(0.0, score), 2)
    penalty_txt = (
        f", under-level penalty -{underlevel_penalty:.1f}" if underlevel_penalty > 0 else ""
    )
    reason = (
        f"Meta {mode} army '{army.name}' (TH{army.town_hall_level}): "
        f"troop readiness {troop_ratio_sum:.0%}, {used_space}/{camp_capacity} camp space, "
        f"{len(heroes)} hero(es) available{penalty_txt}."
    )
    return ArmyChoice(
        army.id, army.name, mode, comp, spells, siege, heroes, equipment, score, reason, False, ()
    )


def _build_fallback_army(
    mode: ArmyMode,
    town_hall: int,
    unlocked: Mapping[str, int],
    camp_capacity: int,
    spell_capacity: int,
    siege_available: bool,
    heroes_available: Mapping[str, bool],
    rejected: list[ArmyCandidateSummary],
    gd: GameData,
) -> ArmyChoice:
    usable: list[tuple[float, str, int]] = []
    for tid, troop in sorted(gd.troops.items()):
        lvl = effective_troop_level(troop, town_hall, unlocked)
        if lvl <= 0 or troop.housing_space > camp_capacity:
            continue
        if tid in ("wall_breaker", "super_wall_breaker", "healer", "druid", "headhunter"):
            continue
        ratio = min(1.0, lvl / max(1, troop_max_level_for_th(troop, town_hall, gd)))
        bonus = (
            0.25
            if (mode == "farm" and tid in _FAST_FARM_TROOPS)
            else (0.20 if (mode == "war" and troop.housing_space >= 10) else 0.0)
        )
        usable.append((ratio + bonus, tid, lvl))

    if not usable:
        for tid, troop in sorted(gd.troops.items()):
            lvl = effective_troop_level(troop, town_hall, unlocked)
            if lvl > 0 and troop.housing_space <= camp_capacity:
                usable.append((float(lvl), tid, lvl))
    if not usable:
        raise ValueError(f"No unlocked troop fits camp_capacity={camp_capacity} for TH{town_hall}")

    usable.sort(key=lambda item: (-item[0], item[1]))
    primary_id = usable[0][1]
    primary_hs = gd.troops[primary_id].housing_space
    comp = {primary_id: camp_capacity // primary_hs}
    rem = camp_capacity - comp[primary_id] * primary_hs
    for fid in sorted(
        [tid for _, tid, _ in usable if tid != primary_id],
        key=lambda tid: (gd.troops[tid].housing_space, tid),
    ):
        fhs = gd.troops[fid].housing_space
        if rem >= fhs:
            comp[fid] = rem // fhs
            rem -= comp[fid] * fhs

    spells = adapt_spells_to_capacity({}, spell_capacity, unlocked, gd)
    siege = select_siege(None, siege_available, unlocked, gd)
    heroes, equipment = select_heroes_and_equipment({}, town_hall, unlocked, heroes_available, gd)
    used_space = sum(gd.troops[tid].housing_space * cnt for tid, cnt in comp.items())
    reason = (
        f"Fallback mass-{gd.troops[primary_id].name} {mode} army: no army_meta preset matched "
        f"TH{town_hall} unlocked units ({len(rejected)} preset(s) skipped); filled "
        f"{used_space}/{camp_capacity} camp space."
    )
    return ArmyChoice(
        f"fallback_{mode}_{primary_id}",
        f"Fallback Mass {gd.troops[primary_id].name}",
        mode,
        dict(sorted(comp.items())),
        spells,
        siege,
        heroes,
        equipment,
        round(min(65.0, 50.0 * usable[0][0]), 2),
        reason,
        True,
        tuple(rejected[:6]),
    )


def choose_army(
    mode: ArmyMode,
    town_hall: int,
    unlocked: Mapping[str, int],
    camp_capacity: int,
    spell_capacity: int,
    siege_available: bool,
    heroes_available: Mapping[str, bool],
    *,
    game_data: GameData | None = None,
) -> ArmyChoice:
    """Select the best feasible farming or war army for the account's unlocked units."""
    gd = _default_game_data() if game_data is None else game_data
    validate_army_inputs(
        mode,
        town_hall,
        unlocked,
        camp_capacity,
        spell_capacity,
        siege_available,
        heroes_available,
        gd,
    )

    target_purpose = "farming" if mode == "farm" else "war"
    eligible: list[ArmyChoice] = []
    rejected: list[ArmyCandidateSummary] = []

    if gd.army_meta is not None:
        presets = [
            a
            for a in gd.army_meta.armies
            if a.purpose == target_purpose and a.town_hall_level <= town_hall
        ]
        # Prefer presets within 1 TH level when exact-TH presets exist.
        if any(a.town_hall_level == town_hall for a in presets):
            presets = [a for a in presets if a.town_hall_level >= town_hall - 1]
        for army in presets:
            outcome = _evaluate_candidate(
                army,
                mode,
                town_hall,
                unlocked,
                camp_capacity,
                spell_capacity,
                siege_available,
                heroes_available,
                gd,
            )
            if isinstance(outcome, ArmyChoice):
                eligible.append(outcome)
            else:
                rejected.append(outcome)

    if not eligible:
        return _build_fallback_army(
            mode,
            town_hall,
            unlocked,
            camp_capacity,
            spell_capacity,
            siege_available,
            heroes_available,
            rejected,
            gd,
        )

    eligible.sort(key=lambda c: (-c.score, c.army_id))
    best = eligible[0]
    alts = tuple(
        ArmyCandidateSummary(c.army_id, c.name, c.score, c.is_fallback, c.reason)
        for c in eligible[1:]
    ) + tuple(rejected)
    return ArmyChoice(
        best.army_id,
        best.name,
        best.mode,
        best.composition,
        best.spells,
        best.siege,
        best.heroes,
        best.equipment,
        best.score,
        best.reason,
        best.is_fallback,
        alts,
    )
