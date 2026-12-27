"""Strict loaders for validated Clash of Clans Home Village JSON game data."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from cocdata._army_parsers import (
    parse_army_meta,
    parse_hero_equipment,
    parse_pet,
    parse_siege_machine,
    parse_spell,
)
from cocdata._army_validation import (
    validate_army_meta,
    validate_hero_equipment,
    validate_super_troop_links,
)
from cocdata._json_utils import (
    read_json,
    reject_unknown_keys,
    require_dict,
    require_int,
    require_str,
)
from cocdata._parsers import (
    parse_building,
    parse_hero,
    parse_limit_map,
    parse_trap,
    parse_troop,
)
from cocdata.army_models import (
    ArmyMetaCatalog,
    HeroEquipmentType,
    PetType,
    SiegeMachineType,
    SpellType,
)
from cocdata.models import (
    BuildingType,
    GameData,
    HeroType,
    TownHallLimits,
    TrapType,
    TroopType,
)
from cocdata.validation import (
    DataValidationError,
    validate_town_hall_limits,
    validate_unique_german_names,
)

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"

_TH_LIMITS_KEYS = frozenset(
    {"town_hall_level", "source", "fetched_at", "buildings", "traps", "heroes"}
)


def _load_collection(data_dir: Path | None, folder: str, label: str, parser: Any) -> dict[str, Any]:
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    target_dir = base_dir / folder
    if not target_dir.is_dir():
        raise DataValidationError(f"{label} directory not found: {target_dir}")
    items: dict[str, Any] = {}
    for path in sorted(target_dir.glob("*.json")):
        item = parser(read_json(path), path.name)
        if item.id in items:
            raise DataValidationError(f"{path.name}: duplicate {label.lower()} id '{item.id}'")
        items[item.id] = item
    if not items:
        raise DataValidationError(f"No {label.lower()} JSON files found in {target_dir}")
    return items


def load_buildings(data_dir: Path | None = None) -> dict[str, BuildingType]:
    """Load and validate all building definitions from ``buildings/*.json``."""
    return _load_collection(data_dir, "buildings", "Buildings", parse_building)


def load_traps(data_dir: Path | None = None) -> dict[str, TrapType]:
    """Load and validate all trap definitions from ``traps/*.json``."""
    return _load_collection(data_dir, "traps", "Traps", parse_trap)


def load_heroes(data_dir: Path | None = None) -> dict[str, HeroType]:
    """Load and validate all hero definitions from ``heroes/*.json``."""
    return _load_collection(data_dir, "heroes", "Heroes", parse_hero)


def load_troops(data_dir: Path | None = None) -> dict[str, TroopType]:
    """Load and validate all troop definitions from ``troops/*.json``."""
    troops = _load_collection(data_dir, "troops", "Troops", parse_troop)
    validate_super_troop_links(troops)
    return troops


def load_siege_machines(data_dir: Path | None = None) -> dict[str, SiegeMachineType]:
    """Load and validate all Siege Machine definitions from ``siege_machines/*.json``."""
    return _load_collection(data_dir, "siege_machines", "Siege machines", parse_siege_machine)


def load_spells(data_dir: Path | None = None) -> dict[str, SpellType]:
    """Load and validate all Spell definitions from ``spells/*.json``."""
    return _load_collection(data_dir, "spells", "Spells", parse_spell)


def load_pets(data_dir: Path | None = None) -> dict[str, PetType]:
    """Load and validate all Hero Pet definitions from ``pets/*.json``."""
    return _load_collection(data_dir, "pets", "Pets", parse_pet)


def load_hero_equipment(
    data_dir: Path | None = None,
    *,
    heroes: dict[str, HeroType] | None = None,
) -> dict[str, HeroEquipmentType]:
    """Load and validate all Hero Equipment definitions from ``hero_equipment/*.json``."""
    equipment = _load_collection(data_dir, "hero_equipment", "Hero equipment", parse_hero_equipment)
    if heroes is not None:
        for item in equipment.values():
            validate_hero_equipment(item, heroes=heroes)
    return equipment


def load_army_meta(
    data_dir: Path | None = None,
    *,
    troops: dict[str, TroopType] | None = None,
    spells: dict[str, SpellType] | None = None,
    siege_machines: dict[str, SiegeMachineType] | None = None,
    heroes: dict[str, HeroType] | None = None,
    hero_equipment: dict[str, HeroEquipmentType] | None = None,
) -> ArmyMetaCatalog:
    """Load and validate community-recommended meta armies from ``army_meta.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    meta_path = base_dir / "army_meta.json"
    if not meta_path.is_file():
        raise DataValidationError(f"Army meta file not found: {meta_path}")
    catalog = parse_army_meta(read_json(meta_path), meta_path.name)
    validate_army_meta(
        catalog,
        troops=troops,
        spells=spells,
        siege_machines=siege_machines,
        heroes=heroes,
        hero_equipment=hero_equipment,
    )
    return catalog


def load_town_hall_limits(
    data_dir: Path | None = None,
    buildings: dict[str, BuildingType] | None = None,
    *,
    traps: dict[str, TrapType] | None = None,
    heroes: dict[str, HeroType] | None = None,
) -> dict[int, TownHallLimits]:
    """Load and validate Town Hall limits from ``town_hall_limits/*.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    limits_dir = base_dir / "town_hall_limits"
    if not limits_dir.is_dir():
        raise DataValidationError(f"Town Hall limits directory not found: {limits_dir}")

    limits: dict[int, TownHallLimits] = {}
    filenames_by_th: dict[int, str] = {}
    for path in sorted(limits_dir.glob("*.json")):
        raw = read_json(path)
        reject_unknown_keys(raw, _TH_LIMITS_KEYS, path.name)
        th_level = require_int(raw, "town_hall_level", path.name)
        name_match = re.fullmatch(r"th(\d+)\.json", path.name)
        if name_match is not None and th_level != int(name_match.group(1)):
            raise DataValidationError(
                f"{path.name}: town_hall_level {th_level} does not match filename "
                f"(expected {int(name_match.group(1))})"
            )
        source = require_str(raw, "source", path.name)
        fetched_at = require_str(raw, "fetched_at", path.name)
        b_map = parse_limit_map(require_dict(raw, "buildings", path.name), path.name, "buildings")
        t_map = (
            parse_limit_map(require_dict(raw, "traps", path.name), path.name, "traps")
            if "traps" in raw
            else {}
        )
        h_map = (
            parse_limit_map(require_dict(raw, "heroes", path.name), path.name, "heroes")
            if "heroes" in raw
            else {}
        )
        if th_level in limits:
            raise DataValidationError(f"{path.name}: duplicate Town Hall level {th_level}")
        filenames_by_th[th_level] = path.name
        limits[th_level] = TownHallLimits(
            town_hall_level=th_level,
            buildings=b_map,
            traps=t_map,
            heroes=h_map,
            source=source,
            fetched_at=fetched_at,
        )

    try:
        validate_town_hall_limits(limits, buildings=buildings, traps=traps, heroes=heroes)
    except DataValidationError as exc:
        message = str(exc)
        match = re.match(r"^TH(\d+)\b(.*)$", message)
        if match and (filename := filenames_by_th.get(int(match.group(1)))) is not None:
            raise DataValidationError(f"{filename}{match.group(2)}") from exc
        gap_match = re.search(r"got (\d+)\)$", message)
        if gap_match and (filename := filenames_by_th.get(int(gap_match.group(1)))) is not None:
            raise DataValidationError(f"{filename}: {message}") from exc
        raise
    return limits


def _validate_unique_army_german_names(
    troops: dict[str, TroopType],
    siege_machines: dict[str, SiegeMachineType],
    spells: dict[str, SpellType],
    pets: dict[str, PetType],
    hero_equipment: dict[str, HeroEquipmentType],
) -> None:
    seen: dict[str, str] = {}
    for kind, catalog in (
        ("troop", troops),
        ("siege_machine", siege_machines),
        ("spell", spells),
        ("pet", pets),
        ("hero_equipment", hero_equipment),
    ):
        for eid, entity in catalog.items():
            name_de = getattr(entity, "name_de", "")
            if not name_de:
                continue
            key = name_de.casefold()
            if key in seen:
                raise DataValidationError(
                    f"duplicate army name_de {name_de!r} shared by {seen[key]} and {kind}:{eid}"
                )
            seen[key] = f"{kind}:{eid}"


def _load_game_data_uncached(data_dir: Path | None) -> GameData:
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    buildings = load_buildings(base_dir)
    troops = load_troops(base_dir)
    traps = load_traps(base_dir) if (data_dir is None or (base_dir / "traps").is_dir()) else {}
    heroes = load_heroes(base_dir) if (data_dir is None or (base_dir / "heroes").is_dir()) else {}
    siege_machines = (
        load_siege_machines(base_dir)
        if (data_dir is None or (base_dir / "siege_machines").is_dir())
        else {}
    )
    spells = load_spells(base_dir) if (data_dir is None or (base_dir / "spells").is_dir()) else {}
    pets = load_pets(base_dir) if (data_dir is None or (base_dir / "pets").is_dir()) else {}
    hero_equipment = (
        load_hero_equipment(base_dir, heroes=heroes or None)
        if (data_dir is None or (base_dir / "hero_equipment").is_dir())
        else {}
    )
    army_meta = (
        load_army_meta(
            base_dir,
            troops=troops,
            spells=spells or None,
            siege_machines=siege_machines or None,
            heroes=heroes or None,
            hero_equipment=hero_equipment or None,
        )
        if (data_dir is None or (base_dir / "army_meta.json").is_file())
        else None
    )
    validate_unique_german_names(buildings, traps=traps, heroes=heroes)
    _validate_unique_army_german_names(troops, siege_machines, spells, pets, hero_equipment)
    limits = load_town_hall_limits(
        base_dir, buildings=buildings, traps=traps or None, heroes=heroes or None
    )
    return GameData(
        buildings=buildings,
        troops=troops,
        town_hall_limits=limits,
        traps=traps,
        heroes=heroes,
        siege_machines=siege_machines,
        spells=spells,
        pets=pets,
        hero_equipment=hero_equipment,
        army_meta=army_meta,
    )


@lru_cache(maxsize=1)
def _load_default_game_data() -> GameData:
    return _load_game_data_uncached(None)


def load_game_data(data_dir: Path | None = None) -> GameData:
    """Load and cross-validate all Home Village game data tables (cached for default data)."""
    if data_dir is None or data_dir.resolve() == DEFAULT_DATA_DIR.resolve():
        return _load_default_game_data()
    return _load_game_data_uncached(data_dir)
