"""JSON-backed Clash of Clans account profile models and persistence."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from cocdata import (
    BuilderBaseData,
    GameData,
    load_builder_base_data,
    load_game_data,
)

DEFAULT_PROFILE_DATA_DIR = Path(__file__).resolve().parent / "data"

HeroStatus = Literal["ready", "upgrading"]
VALID_HERO_STATUSES: frozenset[str] = frozenset({"ready", "upgrading"})
InProgressKind = Literal["building", "trap", "hero", "weapon"]
VALID_IN_PROGRESS_KINDS: frozenset[str] = frozenset({"building", "trap", "hero", "weapon"})
HV_RESOURCES: tuple[str, ...] = ("gold", "elixir", "dark_elixir")
BB_RESOURCES: tuple[str, ...] = ("builder_gold", "builder_elixir")

# Spell capacity per Spell Factory level (in-game values, Clash of Clans Wiki)
# plus +1 from Dark Spell Factory >= level 1.
_SPELL_FACTORY_CAPACITY: dict[int, int] = {
    1: 2,
    2: 4,
    3: 6,
    4: 8,
    5: 10,
    6: 10,
    7: 10,
    8: 10,
    9: 10,
    10: 10,
}


class AccountValidationError(ValueError):
    """Raised when an ``AccountProfile`` violates ``cocdata`` rules or schema constraints."""

    def __init__(self, errors: list[str] | tuple[str, ...]) -> None:
        self.errors: tuple[str, ...] = tuple(errors)
        joined = "; ".join(self.errors)
        super().__init__(f"AccountProfile validation failed ({len(self.errors)}): {joined}")


@dataclass(frozen=True, slots=True)
class StorageState:
    """Current resource amount and storage capacity for one resource."""

    amount: int
    capacity: int

    def __post_init__(self) -> None:
        if type(self.amount) is not int or self.amount < 0:
            raise ValueError(f"StorageState.amount must be an int >= 0, got {self.amount!r}")
        if type(self.capacity) is not int or self.capacity <= 0:
            raise ValueError(f"StorageState.capacity must be an int > 0, got {self.capacity!r}")

    @property
    def fill_ratio(self) -> float:
        return self.amount / self.capacity

    def to_dict(self) -> dict[str, int]:
        return {"amount": self.amount, "capacity": self.capacity}

    @classmethod
    def from_dict(cls, raw: object, *, field_name: str) -> "StorageState":
        if not isinstance(raw, Mapping):
            raise ValueError(f"{field_name} must be an object with 'amount' and 'capacity'")
        if "amount" not in raw or "capacity" not in raw:
            raise ValueError(f"{field_name} must contain both 'amount' and 'capacity'")
        return cls(amount=raw["amount"], capacity=raw["capacity"])


def _opt_int(val: object, min_val: int, field: str) -> None:
    if val is not None and (type(val) is not int or val < min_val):
        raise ValueError(f"{field} must be int >= {min_val} or None, got {val!r}")


@dataclass(frozen=True, slots=True)
class HeroState:
    """Hero level and builder availability status (with optional remaining upgrade time)."""

    level: int
    status: HeroStatus = "ready"
    remaining_s: int | None = None

    def __post_init__(self) -> None:
        if type(self.level) is not int or self.level < 1:
            raise ValueError(f"HeroState.level must be an int >= 1, got {self.level!r}")
        if self.status not in VALID_HERO_STATUSES:
            raise ValueError(f"HeroState.status invalid: {self.status!r}")
        _opt_int(self.remaining_s, 0, "HeroState.remaining_s")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"level": self.level, "status": self.status}
        if self.remaining_s is not None:
            out["remaining_s"] = self.remaining_s
        return out

    @classmethod
    def from_dict(cls, raw: object, *, field_name: str) -> "HeroState":
        if not isinstance(raw, Mapping) or "level" not in raw:
            raise ValueError(f"{field_name} must be an object with 'level'")
        return cls(raw["level"], raw.get("status", "ready"), raw.get("remaining_s"))


@dataclass(frozen=True, slots=True)
class InProgressUpgrade:
    """One currently running builder upgrade with optional remaining seconds."""

    name: str
    kind: InProgressKind
    remaining_s: int | None = None
    target_level: int | None = None
    target_level_estimated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError(f"InProgressUpgrade.name must be a non-empty str, got {self.name!r}")
        if self.kind not in VALID_IN_PROGRESS_KINDS:
            raise ValueError(f"InProgressUpgrade.kind invalid: {self.kind!r}")
        _opt_int(self.remaining_s, 0, "InProgressUpgrade.remaining_s")
        _opt_int(self.target_level, 1, "InProgressUpgrade.target_level")
        if type(self.target_level_estimated) is not bool:
            raise ValueError(
                f"InProgressUpgrade.target_level_estimated must be bool, "
                f"got {self.target_level_estimated!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "remaining_s": self.remaining_s,
        }
        if self.target_level is not None:
            out["target_level"] = self.target_level
        if self.target_level_estimated:
            out["target_level_estimated"] = True
        return out

    @classmethod
    def from_dict(cls, raw: object, *, field_name: str) -> "InProgressUpgrade":
        if not isinstance(raw, Mapping) or "name" not in raw or "kind" not in raw:
            raise ValueError(f"{field_name} must be an object with 'name' and 'kind'")
        return cls(
            raw["name"],
            raw["kind"],
            raw.get("remaining_s"),
            raw.get("target_level"),
            raw.get("target_level_estimated", False),
        )


@dataclass(frozen=True, slots=True)
class BuildersState:
    """Free and total builder counts."""

    free: int
    total: int

    def __post_init__(self) -> None:
        if type(self.total) is not int or self.total < 1:
            raise ValueError(f"BuildersState.total must be an int >= 1, got {self.total!r}")
        if type(self.free) is not int or self.free < 0 or self.free > self.total:
            raise ValueError(
                f"BuildersState.free must be between 0 and total ({self.total}), got {self.free!r}"
            )

    @property
    def busy(self) -> int:
        return self.total - self.free

    def to_dict(self) -> dict[str, int]:
        return {"free": self.free, "total": self.total}

    @classmethod
    def from_dict(cls, raw: object, *, field_name: str) -> "BuildersState":
        if not isinstance(raw, Mapping):
            raise ValueError(f"{field_name} must be an object with 'free' and 'total'")
        if "free" not in raw or "total" not in raw:
            raise ValueError(f"{field_name} must contain both 'free' and 'total'")
        return cls(free=raw["free"], total=raw["total"])


def _parse_level_lists(raw: object, *, field_name: str) -> dict[str, tuple[int, ...]]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} must be a mapping of entity_id -> list[int]")
    result: dict[str, tuple[int, ...]] = {}
    for key, vals in raw.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{field_name} key must be a non-empty str, got {key!r}")
        if not isinstance(vals, (list, tuple)):
            raise ValueError(f"{field_name}[{key!r}] must be a list of int levels")
        for idx, lvl in enumerate(vals):
            if type(lvl) is not int or lvl < 1:
                raise ValueError(f"{field_name}[{key!r}][{idx}] must be an int >= 1, got {lvl!r}")
        result[key] = tuple(vals)
    return result


def _parse_walls(raw: object, *, field_name: str) -> dict[int, int]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} must be a mapping of level -> count")
    walls: dict[int, int] = {}
    for key, cnt in raw.items():
        if isinstance(key, str):
            try:
                lvl = int(key)
            except ValueError as exc:
                raise ValueError(f"{field_name} level key must be an integer, got {key!r}") from exc
        elif type(key) is int:
            lvl = key
        else:
            raise ValueError(f"{field_name} level key must be an integer, got {key!r}")
        if lvl < 1:
            raise ValueError(f"{field_name} level must be >= 1, got {lvl!r}")
        if type(cnt) is not int or cnt < 0:
            raise ValueError(f"{field_name}[{lvl}] count must be an int >= 0, got {cnt!r}")
        if cnt > 0:
            walls[lvl] = walls.get(lvl, 0) + cnt
    return walls


def _parse_int_map(raw: object, *, field_name: str) -> dict[str, int]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} must be a mapping of entity_id -> int level")
    out: dict[str, int] = {}
    for key, val in raw.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{field_name} key must be a non-empty str, got {key!r}")
        if type(val) is not int or val < 1:
            raise ValueError(f"{field_name}[{key!r}] must be an int >= 1, got {val!r}")
        out[key] = val
    return out


def _parse_heroes(raw: object, *, field_name: str) -> dict[str, HeroState]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} must be a mapping of hero_id -> HeroState")
    return {
        hid: HeroState.from_dict(val, field_name=f"{field_name}[{hid!r}]")
        for hid, val in raw.items()
    }


def _parse_storages(raw: object, *, field_name: str) -> dict[str, StorageState]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} must be a mapping of resource -> StorageState")
    return {
        res: StorageState.from_dict(val, field_name=f"{field_name}[{res!r}]")
        for res, val in raw.items()
    }


def _parse_in_progress(raw: object, *, field_name: str) -> tuple[InProgressUpgrade, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"{field_name} must be a list of in-progress upgrade objects")
    return tuple(
        InProgressUpgrade.from_dict(item, field_name=f"{field_name}[{idx}]")
        for idx, item in enumerate(raw)
    )


@dataclass(frozen=True, slots=True)
class BuilderBaseProfile:
    """Separate Builder Base snapshot inside an ``AccountProfile``."""

    builder_hall_level: int
    buildings: dict[str, tuple[int, ...]]
    walls: dict[int, int]
    heroes: dict[str, HeroState]
    troops: dict[str, int]
    storages: dict[str, StorageState]
    builders: BuildersState
    traps: dict[str, tuple[int, ...]] = field(default_factory=dict)
    estimated: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.builder_hall_level) is not int or self.builder_hall_level < 1:
            raise ValueError(
                f"BuilderBaseProfile.builder_hall_level must be an int >= 1, "
                f"got {self.builder_hall_level!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "builder_hall_level": self.builder_hall_level,
            "buildings": {k: list(v) for k, v in sorted(self.buildings.items())},
            "traps": {k: list(v) for k, v in sorted(self.traps.items())},
            "walls": {str(k): v for k, v in sorted(self.walls.items())},
            "heroes": {k: v.to_dict() for k, v in sorted(self.heroes.items())},
            "troops": dict(sorted(self.troops.items())),
            "storages": {k: v.to_dict() for k, v in sorted(self.storages.items())},
            "builders": self.builders.to_dict(),
            "estimated": dict(sorted(self.estimated.items())),
        }

    @classmethod
    def from_dict(cls, raw: object) -> "BuilderBaseProfile":
        if not isinstance(raw, Mapping):
            raise ValueError("builder_base must be a JSON object")
        if "builder_hall_level" not in raw:
            raise ValueError("builder_base.builder_hall_level is required")
        estimated_raw = raw.get("estimated", {})
        if not isinstance(estimated_raw, Mapping):
            raise ValueError("builder_base.estimated must be an object")
        return cls(
            builder_hall_level=raw["builder_hall_level"],
            buildings=_parse_level_lists(
                raw.get("buildings", {}), field_name="builder_base.buildings"
            ),
            traps=_parse_level_lists(raw.get("traps", {}), field_name="builder_base.traps"),
            walls=_parse_walls(raw.get("walls", {}), field_name="builder_base.walls"),
            heroes=_parse_heroes(raw.get("heroes", {}), field_name="builder_base.heroes"),
            troops=_parse_int_map(raw.get("troops", {}), field_name="builder_base.troops"),
            storages=_parse_storages(raw.get("storages", {}), field_name="builder_base.storages"),
            builders=BuildersState.from_dict(
                raw.get("builders"), field_name="builder_base.builders"
            ),
            estimated={str(k): str(v) for k, v in estimated_raw.items()},
        )


@dataclass(frozen=True, slots=True)
class AccountProfile:
    """Complete JSON-serialisable Clash of Clans account state."""

    town_hall_level: int
    buildings: dict[str, tuple[int, ...]]
    walls: dict[int, int]
    heroes: dict[str, HeroState]
    troops: dict[str, int]
    spells: dict[str, int]
    siege_machines: dict[str, int]
    storages: dict[str, StorageState]
    builders: BuildersState
    traps: dict[str, tuple[int, ...]] = field(default_factory=dict)
    equipment: dict[str, int] = field(default_factory=dict)
    pets: dict[str, int] = field(default_factory=dict)
    builder_base: BuilderBaseProfile | None = None
    estimated: dict[str, str] = field(default_factory=dict)
    in_progress: tuple[InProgressUpgrade, ...] = ()
    menu_prices: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.town_hall_level) is not int or self.town_hall_level < 1:
            raise ValueError(
                f"AccountProfile.town_hall_level must be an int >= 1, got {self.town_hall_level!r}"
            )

    def camp_capacity(self, game_data: GameData) -> int:
        """Compute total Army Camp housing space from placed Army Camp levels."""
        camps = self.buildings.get("army_camp", ())
        if not camps:
            return 20
        camp_def = game_data.buildings["army_camp"]
        total = 0
        for lvl in camps:
            hs = camp_def.get_level(lvl).housing_space
            total += hs if hs is not None else 0
        return max(1, total)

    def spell_capacity(self) -> int:
        """Compute Home Village spell housing space from Spell Factories."""
        sf = self.buildings.get("spell_factory", ())
        dsf = self.buildings.get("dark_spell_factory", ())
        base = _SPELL_FACTORY_CAPACITY.get(max(sf), 0) if sf else 0
        dark = 1 if dsf and max(dsf) >= 1 else 0
        return base + dark

    def siege_available(self) -> bool:
        return bool(self.buildings.get("workshop")) and bool(self.siege_machines)

    def unlocked_army_levels(self) -> dict[str, int]:
        """Return combined mapping of troop, spell, siege, hero, and equipment levels."""
        out: dict[str, int] = {}
        out.update(self.troops)
        out.update(self.spells)
        out.update(self.siege_machines)
        out.update(self.equipment)
        for hid, hstate in self.heroes.items():
            out[hid] = hstate.level
        return out

    def heroes_available(self) -> dict[str, bool]:
        """Return availability map (``True`` if hero is ready, ``False`` if upgrading)."""
        return {hid: hstate.status == "ready" for hid, hstate in self.heroes.items()}

    def upgrading_heroes(self) -> tuple[str, ...]:
        """Return sorted hero IDs currently upgrading."""
        return tuple(sorted(hid for hid, h in self.heroes.items() if h.status == "upgrading"))

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "town_hall_level": self.town_hall_level,
            "buildings": {k: list(v) for k, v in sorted(self.buildings.items())},
            "traps": {k: list(v) for k, v in sorted(self.traps.items())},
            "walls": {str(k): v for k, v in sorted(self.walls.items())},
            "heroes": {k: v.to_dict() for k, v in sorted(self.heroes.items())},
            "troops": dict(sorted(self.troops.items())),
            "spells": dict(sorted(self.spells.items())),
            "siege_machines": dict(sorted(self.siege_machines.items())),
            "equipment": dict(sorted(self.equipment.items())),
            "pets": dict(sorted(self.pets.items())),
            "storages": {k: v.to_dict() for k, v in sorted(self.storages.items())},
            "builders": self.builders.to_dict(),
            "builder_base": None if self.builder_base is None else self.builder_base.to_dict(),
            "estimated": dict(sorted(self.estimated.items())),
        }
        if self.in_progress:
            payload["in_progress"] = [u.to_dict() for u in self.in_progress]
        if self.menu_prices:
            payload["menu_prices"] = dict(sorted(self.menu_prices.items()))
        return payload

    @classmethod
    def from_dict(cls, raw: object) -> "AccountProfile":
        if not isinstance(raw, Mapping):
            raise ValueError("AccountProfile JSON root must be an object")
        if "town_hall_level" not in raw:
            raise ValueError("AccountProfile.town_hall_level is required")
        bb_raw = raw.get("builder_base")
        estimated_raw = raw.get("estimated", {})
        if not isinstance(estimated_raw, Mapping):
            raise ValueError("AccountProfile.estimated must be an object")
        return cls(
            town_hall_level=raw["town_hall_level"],
            buildings=_parse_level_lists(raw.get("buildings", {}), field_name="buildings"),
            traps=_parse_level_lists(raw.get("traps", {}), field_name="traps"),
            walls=_parse_walls(raw.get("walls", {}), field_name="walls"),
            heroes=_parse_heroes(raw.get("heroes", {}), field_name="heroes"),
            troops=_parse_int_map(raw.get("troops", {}), field_name="troops"),
            spells=_parse_int_map(raw.get("spells", {}), field_name="spells"),
            siege_machines=_parse_int_map(
                raw.get("siege_machines", {}), field_name="siege_machines"
            ),
            equipment=_parse_int_map(raw.get("equipment", {}), field_name="equipment"),
            pets=_parse_int_map(raw.get("pets", {}), field_name="pets"),
            storages=_parse_storages(raw.get("storages", {}), field_name="storages"),
            builders=BuildersState.from_dict(raw.get("builders"), field_name="builders"),
            builder_base=None if bb_raw is None else BuilderBaseProfile.from_dict(bb_raw),
            estimated={str(k): str(v) for k, v in estimated_raw.items()},
            in_progress=_parse_in_progress(raw.get("in_progress"), field_name="in_progress"),
            menu_prices=_parse_int_map(raw.get("menu_prices", {}), field_name="menu_prices"),
        )


def resolve_profile_path(path: str | Path) -> Path:
    """Resolve a profile path, falling back to packaged profiles in ``cocplan/data``."""
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    packaged = DEFAULT_PROFILE_DATA_DIR / candidate.name
    if len(candidate.parts) == 1 and packaged.is_file():
        return packaged
    raise FileNotFoundError(f"Account profile JSON not found: {path}")


def load_account_profile(
    path: str | Path,
    *,
    validate: bool = True,
    game_data: GameData | None = None,
    builder_base_data: BuilderBaseData | None = None,
) -> AccountProfile:
    """Load and optionally validate an ``AccountProfile`` JSON file."""
    resolved = resolve_profile_path(path)
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    profile = AccountProfile.from_dict(raw)
    if validate:
        from cocplan._account_validation import validate_account_profile

        errors = validate_account_profile(
            profile,
            game_data=game_data or load_game_data(),
            builder_base_data=builder_base_data or load_builder_base_data(),
        )
        if errors:
            raise AccountValidationError(errors)
    return profile


def save_account_profile(profile: AccountProfile, path: str | Path) -> None:
    """Write ``profile`` as formatted JSON to ``path``."""
    target = Path(path)
    target.write_text(
        json.dumps(profile.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
