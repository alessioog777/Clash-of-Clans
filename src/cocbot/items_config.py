"""The ``[items]`` table: magic items and event treats (``config/items.toml``).

A ``[items]`` table in the override file (``config/local.toml``, or the ``--config`` file)
is merged over it key by key. Off and dry by default.
"""

from dataclasses import dataclass
from pathlib import Path

from cocbot.config import _deep_merge, _read_toml, _Section
from cocbot.errors import ConfigError
from cocbot.items_layout import TREATS

ITEMS_FILE = Path("config") / "items.toml"
INTERVAL_S = (60, 7 * 86400)
MAX_USES = 20


@dataclass(frozen=True)
class ItemsConfig:
    enabled: bool
    dry_run: bool
    interval_s: int
    max_uses_per_run: int
    power_potion: bool
    power_min_attacks_left: int
    hero_potion: bool
    builder_potion: bool
    builder_min_long: int
    builder_min_hours_left: float
    builder_use_without_times: bool
    research_potion: bool
    research_min_hours_left: float
    resource_potion: bool
    treats: bool
    loot_treats: tuple[str, ...]
    treat_expire_hours: float
    treat_check_interval_s: int
    log_target_items: bool


def parse_items(section: _Section) -> ItemsConfig:
    """Every key of ``[items]``; a ``ConfigError`` names the one that is wrong."""
    loot = section.string_list("loot_treats")
    for kind in loot:
        if kind not in TREATS:
            raise ConfigError(f"items.loot_treats: unknown treat {kind!r} (known: {TREATS})")
    return ItemsConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        interval_s=section.integer("interval_s", *INTERVAL_S),
        max_uses_per_run=section.integer("max_uses_per_run", 1, MAX_USES),
        power_potion=section.boolean("power_potion"),
        power_min_attacks_left=section.integer("power_min_attacks_left", 1, 100),
        hero_potion=section.boolean("hero_potion"),
        builder_potion=section.boolean("builder_potion"),
        builder_min_long=section.integer("builder_min_long", 1, 6),
        builder_min_hours_left=section.number("builder_min_hours_left", 1, 240),
        builder_use_without_times=section.boolean("builder_use_without_times"),
        research_potion=section.boolean("research_potion"),
        research_min_hours_left=section.number("research_min_hours_left", 1, 480),
        resource_potion=section.boolean("resource_potion"),
        treats=section.boolean("treats"),
        loot_treats=loot,
        treat_expire_hours=section.number("treat_expire_hours", 0, 48, low_open=True),
        treat_check_interval_s=section.integer("treat_check_interval_s", *INTERVAL_S),
        log_target_items=section.boolean("log_target_items"),
    )


def load_items_config(root: Path, override: Path | None = None) -> ItemsConfig:
    """``config/items.toml`` under ``root`` with the ``[items]`` table of ``override``
    (else ``config/local.toml`` when present) merged over it."""
    data = _read_toml(root / ITEMS_FILE)
    table = data.get("items")
    if not isinstance(table, dict):
        raise ConfigError(f"{ITEMS_FILE}: needs an [items] table")
    path = override if override is not None else root / "config" / "local.toml"
    if override is not None or path.is_file():
        extra = _read_toml(path).get("items")
        if extra is not None:
            if not isinstance(extra, dict):
                raise ConfigError(f"{path}: items must be a table")
            table = _deep_merge(table, extra)
    return parse_items(_Section("items", table, ItemsConfig, root))
