"""Validation rules for Home Village Siege Machines, Spells, Pets, Equipment, and Army Meta."""

from cocdata.army_models import (
    ArmyMetaCatalog,
    HeroEquipmentType,
    PetType,
    SiegeMachineType,
    SpellType,
)
from cocdata.models import HeroType, TroopType
from cocdata.validation import (
    VALID_FAVORITE_TARGETS,
    VALID_TARGET_TYPES,
    DataValidationError,
    _validate_metadata,
    _validate_resource,
)

VALID_SPELL_KINDS = frozenset({"elixir", "dark_elixir"})
VALID_EQUIPMENT_RARITIES = frozenset({"common", "epic", "legendary"})
VALID_EQUIPMENT_ABILITY_TYPES = frozenset({"active", "passive"})
VALID_ARMY_PURPOSES = frozenset({"farming", "war"})
NON_DAMAGING_PETS = frozenset({"unicorn"})


def validate_super_troop_links(troops: dict[str, TroopType]) -> None:
    """Ensure every Super Troop references an existing non-super base troop."""
    for tid, troop in troops.items():
        if not troop.is_super:
            continue
        if troop.base_troop is None or troop.base_troop not in troops:
            raise DataValidationError(
                f"{tid}: super troop base_troop {troop.base_troop!r} not found in troops"
            )
        base = troops[troop.base_troop]
        if base.is_super:
            raise DataValidationError(
                f"{tid}: base_troop {troop.base_troop!r} must be a regular troop, not a super troop"
            )
        if troop.min_base_level is None or troop.min_base_level > len(base.levels):
            raise DataValidationError(
                f"{tid}: min_base_level {troop.min_base_level!r} exceeds base troop "
                f"{base.id!r} max level ({len(base.levels)})"
            )


def validate_siege_machine(siege: SiegeMachineType) -> None:
    """Validate a single SiegeMachineType definition."""
    sid = siege.id
    if not sid or not siege.name:
        raise DataValidationError("Siege Machine id and name must be non-empty")
    _validate_metadata(sid, siege.source, siege.fetched_at)
    if siege.housing_space <= 0:
        raise DataValidationError(f"{sid}: housing_space must be positive")
    if siege.movement_speed < 0:
        raise DataValidationError(f"{sid}: movement_speed cannot be negative")
    if siege.favorite_target not in VALID_FAVORITE_TARGETS:
        raise DataValidationError(f"{sid}: invalid favorite_target {siege.favorite_target!r}")
    if siege.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{sid}: invalid target_type {siege.target_type!r}")
    if siege.workshop_required < 1 or siege.unlock_town_hall < 1:
        raise DataValidationError(f"{sid}: workshop_required and unlock_town_hall must be >= 1")
    if not siege.levels:
        raise DataValidationError(f"{sid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_lab: int | None = None
    for expected_level, lvl in enumerate(siege.levels, start=1):
        ctx = f"{sid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{sid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.hitpoints <= 0 or lvl.dps < 0:
            raise DataValidationError(f"{ctx}: hitpoints must be positive and dps non-negative")
        if lvl.research_cost < 0 or lvl.research_time_seconds < 0 or lvl.laboratory_required < 0:
            raise DataValidationError(f"{ctx}: research fields cannot be negative")
        _validate_resource(ctx, "research_resource", lvl.research_resource)
        if prev_cost is not None and lvl.research_cost <= prev_cost:
            raise DataValidationError(
                f"{ctx}: research_cost ({lvl.research_cost}) must increase over {prev_cost}"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(f"{ctx}: hitpoints cannot decrease below {prev_hp}")
        if prev_lab is not None and lvl.laboratory_required < prev_lab:
            raise DataValidationError(
                f"{ctx}: laboratory_required cannot decrease below {prev_lab}"
            )
        prev_cost, prev_hp, prev_lab = lvl.research_cost, lvl.hitpoints, lvl.laboratory_required


def validate_spell(spell: SpellType) -> None:
    """Validate a single SpellType definition."""
    sid = spell.id
    if not sid or not spell.name:
        raise DataValidationError("Spell id and name must be non-empty")
    _validate_metadata(sid, spell.source, spell.fetched_at)
    if spell.spell_kind not in VALID_SPELL_KINDS:
        raise DataValidationError(f"{sid}: invalid spell_kind {spell.spell_kind!r}")
    if spell.housing_space <= 0:
        raise DataValidationError(f"{sid}: housing_space must be positive")
    if spell.radius_tiles < 0:
        raise DataValidationError(f"{sid}: radius_tiles cannot be negative")
    if spell.spell_factory_required < 1 or spell.unlock_town_hall < 1:
        raise DataValidationError(
            f"{sid}: spell_factory_required and unlock_town_hall must be >= 1"
        )
    if not spell.levels:
        raise DataValidationError(f"{sid}: must have at least one level")

    prev_cost: int | None = None
    prev_lab: int | None = None
    for expected_level, lvl in enumerate(spell.levels, start=1):
        ctx = f"{sid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{sid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.research_cost < 0 or lvl.research_time_seconds < 0 or lvl.laboratory_required < 0:
            raise DataValidationError(f"{ctx}: research fields cannot be negative")
        _validate_resource(ctx, "research_resource", lvl.research_resource)
        if prev_cost is not None and lvl.research_cost <= prev_cost:
            raise DataValidationError(
                f"{ctx}: research_cost ({lvl.research_cost}) must increase over {prev_cost}"
            )
        if prev_lab is not None and lvl.laboratory_required < prev_lab:
            raise DataValidationError(
                f"{ctx}: laboratory_required cannot decrease below {prev_lab}"
            )
        prev_cost, prev_lab = lvl.research_cost, lvl.laboratory_required


def validate_pet(pet: PetType) -> None:
    """Validate a single PetType definition."""
    pid = pet.id
    if not pid or not pet.name:
        raise DataValidationError("Pet id and name must be non-empty")
    _validate_metadata(pid, pet.source, pet.fetched_at)
    if pet.movement_speed <= 0 or pet.range_tiles <= 0 or pet.attack_speed_seconds <= 0:
        raise DataValidationError(
            f"{pid}: movement_speed, range_tiles and attack_speed_seconds must be positive"
        )
    if pet.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{pid}: invalid target_type {pet.target_type!r}")
    if pet.pet_house_required < 1 or pet.unlock_town_hall < 1:
        raise DataValidationError(f"{pid}: pet_house_required and unlock_town_hall must be >= 1")
    if not pet.levels:
        raise DataValidationError(f"{pid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_ph: int | None = None
    for expected_level, lvl in enumerate(pet.levels, start=1):
        ctx = f"{pid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{pid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{ctx}: hitpoints must be positive")
        if pid in NON_DAMAGING_PETS:
            if lvl.dps < 0:
                raise DataValidationError(f"{ctx}: dps cannot be negative")
        elif lvl.dps <= 0:
            raise DataValidationError(f"{ctx}: dps must be positive")
        if lvl.upgrade_cost < 0 or lvl.upgrade_time_seconds < 0 or lvl.pet_house_required < 1:
            raise DataValidationError(f"{ctx}: invalid upgrade fields")
        _validate_resource(ctx, "upgrade_resource", lvl.upgrade_resource)
        if prev_cost is not None and lvl.upgrade_cost <= prev_cost:
            raise DataValidationError(
                f"{ctx}: upgrade_cost ({lvl.upgrade_cost}) must increase over {prev_cost}"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(f"{ctx}: hitpoints cannot decrease below {prev_hp}")
        if prev_ph is not None and lvl.pet_house_required < prev_ph:
            raise DataValidationError(f"{ctx}: pet_house_required cannot decrease below {prev_ph}")
        prev_cost, prev_hp, prev_ph = lvl.upgrade_cost, lvl.hitpoints, lvl.pet_house_required


def validate_hero_equipment(
    equipment: HeroEquipmentType,
    *,
    heroes: dict[str, HeroType] | None = None,
) -> None:
    """Validate a single HeroEquipmentType definition."""
    eid = equipment.id
    if not eid or not equipment.name or not equipment.hero_id:
        raise DataValidationError("Hero Equipment id, name and hero_id must be non-empty")
    _validate_metadata(eid, equipment.source, equipment.fetched_at)
    if equipment.rarity not in VALID_EQUIPMENT_RARITIES:
        raise DataValidationError(f"{eid}: invalid rarity {equipment.rarity!r}")
    if equipment.ability_type not in VALID_EQUIPMENT_ABILITY_TYPES:
        raise DataValidationError(f"{eid}: invalid ability_type {equipment.ability_type!r}")
    if equipment.blacksmith_required < 1 or equipment.unlock_town_hall < 1:
        raise DataValidationError(f"{eid}: blacksmith_required and unlock_town_hall must be >= 1")
    if heroes is not None and equipment.hero_id not in heroes:
        raise DataValidationError(f"{eid}: unknown hero_id {equipment.hero_id!r}")
    if not equipment.levels:
        raise DataValidationError(f"{eid}: must have at least one level")

    prev_bs: int | None = None
    for expected_level, lvl in enumerate(equipment.levels, start=1):
        ctx = f"{eid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{eid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.shiny_ore < 0 or lvl.glowy_ore < 0 or lvl.starry_ore < 0:
            raise DataValidationError(f"{ctx}: ore costs cannot be negative")
        if lvl.level > 1 and lvl.shiny_ore <= 0:
            raise DataValidationError(f"{ctx}: shiny_ore must be positive for level > 1")
        if equipment.rarity == "common" and lvl.starry_ore != 0:
            raise DataValidationError(f"{ctx}: common equipment must have starry_ore == 0")
        if lvl.blacksmith_required < 1:
            raise DataValidationError(f"{ctx}: blacksmith_required must be >= 1")
        if prev_bs is not None and lvl.blacksmith_required < prev_bs:
            raise DataValidationError(f"{ctx}: blacksmith_required cannot decrease below {prev_bs}")
        prev_bs = lvl.blacksmith_required


def validate_army_meta(
    catalog: ArmyMetaCatalog,
    *,
    troops: dict[str, TroopType] | None = None,
    spells: dict[str, SpellType] | None = None,
    siege_machines: dict[str, SiegeMachineType] | None = None,
    heroes: dict[str, HeroType] | None = None,
    hero_equipment: dict[str, HeroEquipmentType] | None = None,
) -> None:
    """Validate curated community army meta recommendations and optional cross-references."""
    if not catalog.disclaimer.strip():
        raise DataValidationError("army_meta: disclaimer must be non-empty")
    if not catalog.armies:
        raise DataValidationError("army_meta: armies list must not be empty")

    seen_ids: set[str] = set()
    for army in catalog.armies:
        aid = army.id
        if not aid or not army.name:
            raise DataValidationError("army_meta: army id and name must be non-empty")
        if aid in seen_ids:
            raise DataValidationError(f"army_meta: duplicate army id {aid!r}")
        seen_ids.add(aid)
        _validate_metadata(aid, army.source, army.fetched_at)
        if army.town_hall_level < 1:
            raise DataValidationError(f"{aid}: town_hall_level must be >= 1")
        if army.purpose not in VALID_ARMY_PURPOSES:
            raise DataValidationError(f"{aid}: invalid purpose {army.purpose!r}")
        if not army.is_community_recommendation:
            raise DataValidationError(
                f"{aid}: is_community_recommendation must be True for community meta presets"
            )
        if not army.troops:
            raise DataValidationError(f"{aid}: troops must not be empty")
        for tid, count in army.troops.items():
            if count <= 0:
                raise DataValidationError(f"{aid}: troop count for {tid!r} must be positive")
            if troops is not None and tid not in troops:
                raise DataValidationError(f"{aid}: unknown troop {tid!r}")
        for sid, count in army.spells.items():
            if count <= 0:
                raise DataValidationError(f"{aid}: spell count for {sid!r} must be positive")
            if spells is not None and sid not in spells:
                raise DataValidationError(f"{aid}: unknown spell {sid!r}")
        if (
            army.siege_machine is not None
            and siege_machines is not None
            and army.siege_machine not in siege_machines
        ):
            raise DataValidationError(f"{aid}: unknown siege_machine {army.siege_machine!r}")
        for hid, eq_ids in army.heroes.items():
            if heroes is not None and hid not in heroes:
                raise DataValidationError(f"{aid}: unknown hero {hid!r}")
            for eq_id in eq_ids:
                if hero_equipment is not None:
                    if eq_id not in hero_equipment:
                        raise DataValidationError(f"{aid}: unknown equipment {eq_id!r}")
                    if hero_equipment[eq_id].hero_id != hid:
                        raise DataValidationError(
                            f"{aid}: equipment {eq_id!r} does not belong to hero {hid!r}"
                        )
