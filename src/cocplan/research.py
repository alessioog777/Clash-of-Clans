"""Deterministic Laboratory, Blacksmith (Hero Equipment), and Pet House upgrade planners."""

from dataclasses import dataclass
from typing import Any, Literal

from cocdata import GameData, display_name, load_game_data
from cocplan._account_validation import assert_valid_account_profile
from cocplan.account import AccountProfile
from cocplan.advisor_models import VALID_ADVISOR_MODES, AdvisorMode
from cocplan.army_choice import choose_army

__all__ = [
    "PET_META_PRIORITY",
    "EquipmentStep",
    "PetStep",
    "ResearchKind",
    "ResearchStep",
    "next_equipment",
    "next_pet",
    "next_research",
]

ResearchKind = Literal["troop", "spell", "siege_machine"]

_HERO_META_ORDER: tuple[str, ...] = (
    "grand_warden",
    "archer_queen",
    "royal_champion",
    "barbarian_king",
    "minion_prince",
    "dragon_duke",
)

# Meta priority order for Pet House upgrades (TH14-TH18 community consensus).
PET_META_PRIORITY: tuple[str, ...] = (
    "spirit_fox",
    "phoenix",
    "unicorn",
    "diggy",
    "angry_jelly",
    "frosty",
    "sneezy",
    "electro_owl",
    "poison_lizard",
    "mighty_yak",
    "lassi",
    "greedy_raven",
)


@dataclass(frozen=True, slots=True)
class ResearchStep:
    """One Laboratory upgrade step (troop, spell, or siege machine)."""

    entity_id: str
    display_name: str
    kind: ResearchKind
    from_level: int
    to_level: int
    cost: int
    resource: str
    research_time_seconds: int
    in_meta_army: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "kind": self.kind,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "cost": self.cost,
            "resource": self.resource,
            "research_time_seconds": self.research_time_seconds,
            "in_meta_army": self.in_meta_army,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class EquipmentStep:
    """One Blacksmith hero-equipment upgrade step with Ore costs from ``cocdata``."""

    entity_id: str
    display_name: str
    hero_id: str
    rarity: str
    from_level: int
    to_level: int
    shiny_ore: int | None
    glowy_ore: int | None
    starry_ore: int | None
    ore_note: str | None
    in_meta_army: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "hero_id": self.hero_id,
            "rarity": self.rarity,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "shiny_ore": self.shiny_ore,
            "glowy_ore": self.glowy_ore,
            "starry_ore": self.starry_ore,
            "ore_note": self.ore_note,
            "in_meta_army": self.in_meta_army,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class PetStep:
    """One Pet House upgrade step."""

    entity_id: str
    display_name: str
    from_level: int
    to_level: int
    cost: int
    resource: str
    upgrade_time_seconds: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "cost": self.cost,
            "resource": self.resource,
            "upgrade_time_seconds": self.upgrade_time_seconds,
            "reason": self.reason,
        }


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


def _choose_meta_army(profile: AccountProfile, mode: AdvisorMode, gd: GameData):
    if not profile.troops:
        return None
    try:
        return choose_army(
            mode=mode,
            town_hall=profile.town_hall_level,
            unlocked=profile.unlocked_army_levels(),
            camp_capacity=profile.camp_capacity(gd),
            spell_capacity=profile.spell_capacity(),
            siege_available=profile.siege_available(),
            heroes_available=profile.heroes_available(),
            game_data=gd,
        )
    except ValueError:
        return None


def next_research(
    profile: AccountProfile,
    mode: AdvisorMode = "farm",
    *,
    lab_busy: bool = False,
    active_research: str | None = None,
    game_data: GameData | None = None,
) -> list[ResearchStep]:
    """Return ordered Laboratory upgrades: chosen meta army first, then remaining units.

    There is only one Laboratory slot, so an empty list is returned whenever the lab is
    already occupied (``lab_busy=True`` or ``active_research`` set) or not yet built.
    """
    if mode not in VALID_ADVISOR_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")
    if type(lab_busy) is not bool:
        raise ValueError(f"lab_busy must be a bool, got {lab_busy!r}")
    if active_research is not None and (
        not isinstance(active_research, str) or not active_research.strip()
    ):
        raise ValueError("active_research must be a non-empty str or None")

    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    if lab_busy or active_research is not None:
        return []
    lab_levels = profile.buildings.get("laboratory", ())
    if not lab_levels:
        return []
    lab_level = max(lab_levels)

    army = _choose_meta_army(profile, mode, gd)
    meta_troop_weight: dict[str, int] = {}
    meta_spell_weight: dict[str, int] = {}
    meta_siege: str | None = None
    army_label = "Meta-Armee"
    if army is not None:
        army_label = army.name
        for tid, cnt in army.composition.items():
            tdef = gd.troops.get(tid)
            if tdef is None:
                continue
            base_id = tdef.base_troop if (tdef.is_super and tdef.base_troop) else tid
            meta_troop_weight[base_id] = meta_troop_weight.get(base_id, 0) + (
                tdef.housing_space * cnt
            )
        for sid, cnt in army.spells.items():
            meta_spell_weight[sid] = cnt
        meta_siege = army.siege

    ranked: list[tuple[tuple[int, int, int, int, int, str], ResearchStep]] = []

    # Troops
    for tid, cur_lvl in sorted(profile.troops.items()):
        tdef = gd.troops.get(tid)
        if tdef is None or tdef.is_super:
            continue
        nxt = next((lv for lv in tdef.levels if lv.level == cur_lvl + 1), None)
        if nxt is None or nxt.laboratory_required > lab_level:
            continue
        in_meta = tid in meta_troop_weight
        weight = meta_troop_weight.get(tid, 0)
        bucket = 0 if in_meta else 2
        reason = (
            f"Kern-Truppe der gewählten {mode}-Armee ({army_label})"
            if in_meta
            else "Weitere Labor-Truppe (nach Meta-Armee)"
        )
        step = ResearchStep(
            entity_id=tid,
            display_name=_safe_display(tid),
            kind="troop",
            from_level=cur_lvl,
            to_level=nxt.level,
            cost=nxt.research_cost,
            resource=nxt.research_resource,
            research_time_seconds=nxt.research_time_seconds,
            in_meta_army=in_meta,
            reason=reason,
        )
        ranked.append(((bucket, -weight, 0, cur_lvl, nxt.research_cost, tid), step))

    # Spells
    for sid, cur_lvl in sorted(profile.spells.items()):
        sdef = gd.spells.get(sid)
        if sdef is None:
            continue
        nxt = next((lv for lv in sdef.levels if lv.level == cur_lvl + 1), None)
        if nxt is None or nxt.laboratory_required > lab_level:
            continue
        in_meta = sid in meta_spell_weight
        weight = meta_spell_weight.get(sid, 0)
        bucket = 1 if in_meta else 2
        reason = (
            f"Zauber der gewählten {mode}-Armee ({army_label})"
            if in_meta
            else "Weiterer Labor-Zauber (nach Meta-Armee)"
        )
        step = ResearchStep(
            entity_id=sid,
            display_name=_safe_display(sid),
            kind="spell",
            from_level=cur_lvl,
            to_level=nxt.level,
            cost=nxt.research_cost,
            resource=nxt.research_resource,
            research_time_seconds=nxt.research_time_seconds,
            in_meta_army=in_meta,
            reason=reason,
        )
        ranked.append(((bucket, -weight, 1, cur_lvl, nxt.research_cost, sid), step))

    # Siege machines
    for smid, cur_lvl in sorted(profile.siege_machines.items()):
        smdef = gd.siege_machines.get(smid)
        if smdef is None:
            continue
        nxt = next((lv for lv in smdef.levels if lv.level == cur_lvl + 1), None)
        if nxt is None or nxt.laboratory_required > lab_level:
            continue
        in_meta = smid == meta_siege
        bucket = 1 if in_meta else 2
        reason = (
            f"Belagerungsmaschine der gewählten {mode}-Armee ({army_label})"
            if in_meta
            else "Weitere Belagerungsmaschine (nach Meta-Armee)"
        )
        step = ResearchStep(
            entity_id=smid,
            display_name=_safe_display(smid),
            kind="siege_machine",
            from_level=cur_lvl,
            to_level=nxt.level,
            cost=nxt.research_cost,
            resource=nxt.research_resource,
            research_time_seconds=nxt.research_time_seconds,
            in_meta_army=in_meta,
            reason=reason,
        )
        ranked.append(((bucket, 0, 2, cur_lvl, nxt.research_cost, smid), step))

    ranked.sort(key=lambda pair: pair[0])
    return [step for _, step in ranked]


def next_equipment(
    profile: AccountProfile,
    mode: AdvisorMode = "farm",
    *,
    game_data: GameData | None = None,
) -> list[EquipmentStep]:
    """Return ordered Blacksmith Hero Equipment upgrades with Ore costs from ``cocdata``."""
    if mode not in VALID_ADVISOR_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")
    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    bs_levels = profile.buildings.get("blacksmith", ())
    if not bs_levels:
        return []
    bs_level = max(bs_levels)

    army = _choose_meta_army(profile, mode, gd)
    active_meta_eq: set[str] = set()
    if army is not None:
        for eqs in army.equipment.values():
            active_meta_eq.update(eqs)

    # Secondary meta frequency from army_meta presets at/near profile TH.
    meta_freq: dict[str, int] = {}
    if gd.army_meta is not None:
        for preset in gd.army_meta.armies:
            if preset.town_hall_level <= profile.town_hall_level:
                for eqs in preset.heroes.values():
                    for eqid in eqs:
                        meta_freq[eqid] = meta_freq.get(eqid, 0) + 1

    hero_rank = {h: idx for idx, h in enumerate(_HERO_META_ORDER)}
    ranked: list[tuple[tuple[int, int, int, int, str], EquipmentStep]] = []

    for eqid, cur_lvl in sorted(profile.equipment.items()):
        eqdef = gd.hero_equipment.get(eqid)
        if eqdef is None:
            continue
        nxt = next((lv for lv in eqdef.levels if lv.level == cur_lvl + 1), None)
        if nxt is None or nxt.blacksmith_required > bs_level:
            continue

        shiny = getattr(nxt, "shiny_ore", None)
        glowy = getattr(nxt, "glowy_ore", None)
        starry = getattr(nxt, "starry_ore", None)
        missing_ores = [
            label
            for label, val in (("Shiny", shiny), ("Glowy", glowy), ("Starry", starry))
            if val is None
        ]
        ore_note = (
            f"Fehlende Erz-Werte in cocdata: {', '.join(missing_ores)}" if missing_ores else None
        )

        in_meta = eqid in active_meta_eq
        freq = meta_freq.get(eqid, 0)
        if in_meta:
            bucket = 0
            reason = f"Meta-Ausrüstung für {_safe_display(eqdef.hero_id)} (aktive {mode}-Armee)"
        elif freq > 0:
            bucket = 1
            reason = f"Häufige Meta-Ausrüstung für {_safe_display(eqdef.hero_id)} ({freq}× im Meta)"
        else:
            bucket = 2
            reason = f"Weitere Ausrüstung für {_safe_display(eqdef.hero_id)} ({eqdef.rarity})"

        step = EquipmentStep(
            entity_id=eqid,
            display_name=_safe_display(eqid),
            hero_id=eqdef.hero_id,
            rarity=eqdef.rarity,
            from_level=cur_lvl,
            to_level=nxt.level,
            shiny_ore=shiny,
            glowy_ore=glowy,
            starry_ore=starry,
            ore_note=ore_note,
            in_meta_army=in_meta,
            reason=reason,
        )
        h_idx = hero_rank.get(eqdef.hero_id, len(_HERO_META_ORDER))
        ranked.append(((bucket, -freq if bucket == 1 else h_idx, cur_lvl, 0, eqid), step))

    ranked.sort(key=lambda pair: pair[0])
    return [step for _, step in ranked]


def next_pet(
    profile: AccountProfile,
    *,
    pet_house_busy: bool = False,
    active_pet: str | None = None,
    game_data: GameData | None = None,
) -> list[PetStep]:
    """Return ordered Pet House upgrades (empty when Pet House is missing or busy)."""
    if type(pet_house_busy) is not bool:
        raise ValueError(f"pet_house_busy must be a bool, got {pet_house_busy!r}")
    if active_pet is not None and (not isinstance(active_pet, str) or not active_pet.strip()):
        raise ValueError("active_pet must be a non-empty str or None")

    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)

    if pet_house_busy or active_pet is not None:
        return []
    ph_levels = profile.buildings.get("pet_house", ())
    if not ph_levels:
        return []
    ph_level = max(ph_levels)

    pet_rank = {pid: idx for idx, pid in enumerate(PET_META_PRIORITY)}
    ranked: list[tuple[tuple[int, int, int, str], PetStep]] = []

    for pid, pdef in sorted(gd.pets.items()):
        if pdef.pet_house_required > ph_level:
            continue
        cur_lvl = profile.pets.get(pid, 1)
        nxt = next((lv for lv in pdef.levels if lv.level == cur_lvl + 1), None)
        if nxt is None or nxt.pet_house_required > ph_level:
            continue
        rank_idx = pet_rank.get(pid, len(PET_META_PRIORITY))
        reason = (
            f"Meta-Haustier Priorität #{rank_idx + 1} (Haustier-Haus L{ph_level})"
            if pid in pet_rank
            else f"Haustier-Ausbau (Haustier-Haus L{ph_level})"
        )
        step = PetStep(
            entity_id=pid,
            display_name=_safe_display(pid),
            from_level=cur_lvl,
            to_level=nxt.level,
            cost=nxt.upgrade_cost,
            resource=nxt.upgrade_resource,
            upgrade_time_seconds=nxt.upgrade_time_seconds,
            reason=reason,
        )
        ranked.append(((rank_idx, cur_lvl, nxt.upgrade_cost, pid), step))

    ranked.sort(key=lambda pair: pair[0])
    return [step for _, step in ranked]
