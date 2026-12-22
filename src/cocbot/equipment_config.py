"""The ``[equipment]`` table of ``config/default.toml``: hero equipment upgraded with ore.

Off by default; ``config/local.toml`` may turn it on (merged key by key as every table).
"""

from dataclasses import dataclass

from cocbot.equipment_layout import ITEMS
from cocbot.errors import ConfigError

INTERVAL_S = (60, 7 * 86400)
MAX_PER_CALL = 8
MAX_PER_HOUR = 30
MAX_RESERVE = 1_000_000


@dataclass(frozen=True)
class EquipmentConfig:
    enabled: bool
    dry_run: bool
    interval_s: int
    priority: tuple[str, ...]
    shiny_reserve: int
    glowy_reserve: int
    starry_reserve: int
    allow_starry: bool
    max_upgrades_per_call: int
    max_upgrades_per_hour: int
    refused_backoff_s: int


def parse_equipment(section) -> EquipmentConfig:  # section: config._Section
    """Every key of ``[equipment]``; a ``ConfigError`` names the one that is wrong."""
    priority = section.string_list("priority")
    for item in priority:
        if item not in ITEMS:
            known = ", ".join(ITEMS)
            raise ConfigError(f"equipment.priority: unknown item {item!r} (known: {known})")
    if len(set(priority)) != len(priority):
        raise ConfigError("equipment.priority: an item is named twice")
    return EquipmentConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        interval_s=section.integer("interval_s", *INTERVAL_S),
        priority=priority,
        shiny_reserve=section.integer("shiny_reserve", 0, MAX_RESERVE),
        glowy_reserve=section.integer("glowy_reserve", 0, MAX_RESERVE),
        starry_reserve=section.integer("starry_reserve", 0, MAX_RESERVE),
        allow_starry=section.boolean("allow_starry"),
        max_upgrades_per_call=section.integer("max_upgrades_per_call", 1, MAX_PER_CALL),
        max_upgrades_per_hour=section.integer("max_upgrades_per_hour", 1, MAX_PER_HOUR),
        refused_backoff_s=section.integer("refused_backoff_s", *INTERVAL_S),
    )
