"""Internal JSON parsers for Home Village Siege Machines, Spells, Pets, Equipment, and Army Meta."""

from typing import Any

from cocdata._army_validation import (
    validate_army_meta,
    validate_hero_equipment,
    validate_pet,
    validate_siege_machine,
    validate_spell,
)
from cocdata._json_utils import (
    optional_bool,
    optional_int,
    optional_number,
    optional_str,
    reject_unknown_keys,
    require_bool,
    require_dict,
    require_int,
    require_list,
    require_number,
    require_str,
)
from cocdata.army_models import (
    ArmyMetaCatalog,
    ArmyMetaComposition,
    HeroEquipmentLevel,
    HeroEquipmentType,
    PetLevel,
    PetType,
    SiegeMachineLevel,
    SiegeMachineType,
    SpellLevel,
    SpellType,
)
from cocdata.validation import DataValidationError

_SIEGE_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "housing_space",
        "movement_speed",
        "favorite_target",
        "target_type",
        "workshop_required",
        "unlock_town_hall",
        "levels",
        "source",
        "fetched_at",
    }
)
_SIEGE_LEVEL_KEYS = frozenset(
    {
        "level",
        "hitpoints",
        "dps",
        "research_cost",
        "research_resource",
        "research_time_seconds",
        "laboratory_required",
        "death_damage",
    }
)
_SPELL_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "spell_kind",
        "housing_space",
        "radius_tiles",
        "spell_factory_required",
        "unlock_town_hall",
        "levels",
        "source",
        "fetched_at",
    }
)
_SPELL_LEVEL_KEYS = frozenset(
    {
        "level",
        "research_cost",
        "research_resource",
        "research_time_seconds",
        "laboratory_required",
        "damage",
        "total_healing",
        "duration_seconds",
        "hitpoints",
    }
)
_PET_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "movement_speed",
        "target_type",
        "range_tiles",
        "attack_speed_seconds",
        "pet_house_required",
        "unlock_town_hall",
        "levels",
        "source",
        "fetched_at",
    }
)
_PET_LEVEL_KEYS = frozenset(
    {
        "level",
        "hitpoints",
        "dps",
        "upgrade_cost",
        "upgrade_resource",
        "upgrade_time_seconds",
        "pet_house_required",
        "healing_per_second",
    }
)
_EQUIPMENT_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "hero_id",
        "rarity",
        "ability_type",
        "blacksmith_required",
        "unlock_town_hall",
        "levels",
        "source",
        "fetched_at",
    }
)
_EQUIPMENT_LEVEL_KEYS = frozenset(
    {"level", "shiny_ore", "glowy_ore", "starry_ore", "blacksmith_required"}
)
_ARMY_META_ROOT_KEYS = frozenset({"disclaimer", "armies"})
_ARMY_META_ITEM_KEYS = frozenset(
    {
        "id",
        "name",
        "town_hall_level",
        "purpose",
        "is_community_recommendation",
        "troops",
        "spells",
        "siege_machine",
        "heroes",
        "notes",
        "source",
        "fetched_at",
    }
)


def parse_siege_machine(raw: dict[str, Any], filename: str) -> SiegeMachineType:
    """Parse and validate a SiegeMachineType JSON object."""
    reject_unknown_keys(raw, _SIEGE_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _SIEGE_LEVEL_KEYS, ctx)
        levels.append(
            SiegeMachineLevel(
                level=require_int(entry, "level", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                research_cost=require_int(entry, "research_cost", ctx),
                research_resource=require_str(entry, "research_resource", ctx),  # type: ignore[arg-type]
                research_time_seconds=require_int(entry, "research_time_seconds", ctx),
                laboratory_required=require_int(entry, "laboratory_required", ctx),
                death_damage=optional_int(entry, "death_damage", ctx),
            )
        )
    siege = SiegeMachineType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        housing_space=require_int(raw, "housing_space", filename),
        movement_speed=require_int(raw, "movement_speed", filename),
        favorite_target=require_str(raw, "favorite_target", filename),  # type: ignore[arg-type]
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        workshop_required=require_int(raw, "workshop_required", filename),
        unlock_town_hall=require_int(raw, "unlock_town_hall", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_siege_machine(siege)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return siege


def parse_spell(raw: dict[str, Any], filename: str) -> SpellType:
    """Parse and validate a SpellType JSON object."""
    reject_unknown_keys(raw, _SPELL_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _SPELL_LEVEL_KEYS, ctx)
        levels.append(
            SpellLevel(
                level=require_int(entry, "level", ctx),
                research_cost=require_int(entry, "research_cost", ctx),
                research_resource=require_str(entry, "research_resource", ctx),  # type: ignore[arg-type]
                research_time_seconds=require_int(entry, "research_time_seconds", ctx),
                laboratory_required=require_int(entry, "laboratory_required", ctx),
                damage=optional_number(entry, "damage", ctx),
                total_healing=optional_number(entry, "total_healing", ctx),
                duration_seconds=optional_number(entry, "duration_seconds", ctx),
                hitpoints=optional_int(entry, "hitpoints", ctx),
            )
        )
    spell = SpellType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        spell_kind=require_str(raw, "spell_kind", filename),  # type: ignore[arg-type]
        housing_space=require_int(raw, "housing_space", filename),
        radius_tiles=require_number(raw, "radius_tiles", filename),
        spell_factory_required=require_int(raw, "spell_factory_required", filename),
        unlock_town_hall=require_int(raw, "unlock_town_hall", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_spell(spell)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return spell


def parse_pet(raw: dict[str, Any], filename: str) -> PetType:
    """Parse and validate a PetType JSON object."""
    reject_unknown_keys(raw, _PET_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _PET_LEVEL_KEYS, ctx)
        levels.append(
            PetLevel(
                level=require_int(entry, "level", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                upgrade_cost=require_int(entry, "upgrade_cost", ctx),
                upgrade_resource=require_str(entry, "upgrade_resource", ctx),  # type: ignore[arg-type]
                upgrade_time_seconds=require_int(entry, "upgrade_time_seconds", ctx),
                pet_house_required=require_int(entry, "pet_house_required", ctx),
                healing_per_second=optional_number(entry, "healing_per_second", ctx),
            )
        )
    pet = PetType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        movement_speed=require_int(raw, "movement_speed", filename),
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        range_tiles=require_number(raw, "range_tiles", filename),
        attack_speed_seconds=require_number(raw, "attack_speed_seconds", filename),
        pet_house_required=require_int(raw, "pet_house_required", filename),
        unlock_town_hall=require_int(raw, "unlock_town_hall", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_pet(pet)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return pet


def parse_hero_equipment(raw: dict[str, Any], filename: str) -> HeroEquipmentType:
    """Parse and validate a HeroEquipmentType JSON object."""
    reject_unknown_keys(raw, _EQUIPMENT_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _EQUIPMENT_LEVEL_KEYS, ctx)
        levels.append(
            HeroEquipmentLevel(
                level=require_int(entry, "level", ctx),
                shiny_ore=require_int(entry, "shiny_ore", ctx),
                glowy_ore=require_int(entry, "glowy_ore", ctx),
                starry_ore=require_int(entry, "starry_ore", ctx),
                blacksmith_required=require_int(entry, "blacksmith_required", ctx),
            )
        )
    equipment = HeroEquipmentType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        hero_id=require_str(raw, "hero_id", filename),
        rarity=require_str(raw, "rarity", filename),  # type: ignore[arg-type]
        ability_type=require_str(raw, "ability_type", filename),  # type: ignore[arg-type]
        blacksmith_required=require_int(raw, "blacksmith_required", filename),
        unlock_town_hall=require_int(raw, "unlock_town_hall", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_hero_equipment(equipment)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return equipment


def _parse_int_map(raw: dict[str, Any], ctx: str) -> dict[str, int]:
    parsed: dict[str, int] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k:
            raise DataValidationError(f"{ctx}: key must be non-empty str")
        if type(v) is not int:
            raise DataValidationError(f"{ctx}.{k}: expected int, got {type(v).__name__}")
        parsed[k] = v
    return parsed


def _parse_hero_loadouts(raw: dict[str, Any], ctx: str) -> dict[str, tuple[str, ...]]:
    parsed: dict[str, tuple[str, ...]] = {}
    for hid, eqs in raw.items():
        if not isinstance(hid, str) or not hid:
            raise DataValidationError(f"{ctx}: hero id must be non-empty str")
        if not isinstance(eqs, list) or any(not isinstance(e, str) or not e for e in eqs):
            raise DataValidationError(f"{ctx}.{hid}: equipment list must contain non-empty strings")
        parsed[hid] = tuple(eqs)
    return parsed


def parse_army_meta(raw: dict[str, Any], filename: str) -> ArmyMetaCatalog:
    """Parse and validate an ArmyMetaCatalog JSON object."""
    reject_unknown_keys(raw, _ARMY_META_ROOT_KEYS, filename)
    disclaimer = require_str(raw, "disclaimer", filename)
    armies: list[ArmyMetaComposition] = []
    for idx, entry in enumerate(require_list(raw, "armies", filename)):
        ctx = f"{filename}.armies[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: army entry must be an object")
        reject_unknown_keys(entry, _ARMY_META_ITEM_KEYS, ctx)
        armies.append(
            ArmyMetaComposition(
                id=require_str(entry, "id", ctx),
                name=require_str(entry, "name", ctx),
                town_hall_level=require_int(entry, "town_hall_level", ctx),
                purpose=require_str(entry, "purpose", ctx),  # type: ignore[arg-type]
                is_community_recommendation=require_bool(entry, "is_community_recommendation", ctx),
                troops=_parse_int_map(require_dict(entry, "troops", ctx), f"{ctx}.troops"),
                spells=_parse_int_map(require_dict(entry, "spells", ctx), f"{ctx}.spells"),
                siege_machine=optional_str(entry, "siege_machine", ctx),
                heroes=_parse_hero_loadouts(require_dict(entry, "heroes", ctx), f"{ctx}.heroes"),
                notes=require_str(entry, "notes", ctx),
                source=require_str(entry, "source", ctx),
                fetched_at=require_str(entry, "fetched_at", ctx),
            )
        )
    catalog = ArmyMetaCatalog(disclaimer=disclaimer, armies=tuple(armies))
    try:
        validate_army_meta(catalog)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return catalog
