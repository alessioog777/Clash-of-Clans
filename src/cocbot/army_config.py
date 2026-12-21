"""``config/army.toml``: which cookbook recipe the army routine selects.

Off and dry by default: ``enabled = false`` keeps the routine out of ``cocbot run``,
``dry_run = true`` never sends the "Use" tap. The file is validated as a whole; an id in
``[recipes]`` must be a known recipe (a title template) when the caller knows them.
"""

import re
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from cocbot.errors import ConfigError

FILE = Path("config") / "army.toml"
MAX_TOWN_HALL = 20
MAX_SWIPES = 20
MAX_INTERVAL_H = 24 * 7
_KEYS = {
    "enabled",
    "dry_run",
    "town_hall",
    "min_interval_h",
    "max_swipes",
    "recipes",
    "restore_recipe",
}
_TH_KEY = re.compile(r"th([1-9][0-9]?)")
_RESTORE = re.compile(r"(saved|cookbook):\S.{0,39}")


@dataclass(frozen=True)
class ArmyConfig:
    enabled: bool
    dry_run: bool
    town_hall: int
    min_interval_h: float
    max_swipes: int
    # Town hall level -> recipe ids, best first.
    recipes: Mapping[int, tuple[str, ...]]
    # The account's own army ("saved:<name>" or "cookbook:<id>"); not used by code yet.
    restore_recipe: str | None = None

    def wanted(self) -> tuple[str, ...]:
        """The recipes for the configured town hall, best first (empty: none)."""
        return self.recipes.get(self.town_hall, ())


def _flag(data: Mapping[str, object], key: str, path: Path) -> bool:
    value = data.get(key)
    if type(value) is not bool:
        raise ConfigError(f"{path}: {key} must be true or false")
    return value


def _number(data: Mapping[str, object], key: str, low: float, high: float, path: Path) -> float:
    value = data.get(key)
    if type(value) not in (int, float) or not low <= value <= high:
        raise ConfigError(f"{path}: {key} must be a number between {low:g} and {high:g}")
    return value


def _recipes(
    value: object, known: Collection[str] | None, path: Path
) -> dict[int, tuple[str, ...]]:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{path}: [recipes] must be a table of th<level> = [ids]")
    recipes: dict[int, tuple[str, ...]] = {}
    for key, ids in value.items():
        match = _TH_KEY.fullmatch(key)
        if match is None or int(match.group(1)) > MAX_TOWN_HALL:
            raise ConfigError(f"{path}: recipes key {key!r} must be th1 .. th{MAX_TOWN_HALL}")
        if type(ids) is not list or any(type(i) is not str or not i for i in ids):
            raise ConfigError(f"{path}: recipes.{key} must be a list of recipe ids")
        if len(set(ids)) != len(ids):
            raise ConfigError(f"{path}: recipes.{key} names a recipe twice")
        unknown = [i for i in ids if known is not None and i not in known]
        if unknown:
            raise ConfigError(f"{path}: recipes.{key}: unknown recipe {unknown[0]!r}")
        recipes[int(match.group(1))] = tuple(ids)
    return recipes


def _restore(value: object, path: Path) -> str | None:
    if value is None:
        return None
    if type(value) is not str or _RESTORE.fullmatch(value) is None:
        raise ConfigError(f"{path}: restore_recipe must be 'saved:<name>' or 'cookbook:<id>'")
    return value


def parse_army(
    data: Mapping[str, object], path: Path, known: Collection[str] | None = None
) -> ArmyConfig:
    extra = sorted(set(data) - _KEYS)
    if extra:
        raise ConfigError(f"{path}: unknown key {extra[0]!r}")
    for key in ("town_hall", "max_swipes"):
        if type(data.get(key)) is not int:
            raise ConfigError(f"{path}: {key} must be an integer")
    return ArmyConfig(
        enabled=_flag(data, "enabled", path),
        dry_run=_flag(data, "dry_run", path),
        town_hall=int(_number(data, "town_hall", 1, MAX_TOWN_HALL, path)),
        min_interval_h=float(_number(data, "min_interval_h", 0, MAX_INTERVAL_H, path)),
        max_swipes=int(_number(data, "max_swipes", 1, MAX_SWIPES, path)),
        recipes=_recipes(data.get("recipes", {}), known, path),
        restore_recipe=_restore(data.get("restore_recipe"), path),
    )


def load_army_config(path: Path, known: Collection[str] | None = None) -> ArmyConfig:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read the army file {path}: {exc}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"invalid TOML in the army file {path}: {exc}") from exc
    return parse_army(data, path, known)
