"""The ``[zap]`` table of ``config/default.toml``: spells on air defenses (``attack_aim``)."""

from dataclasses import dataclass

from cocbot.errors import ConfigError

MODES = ("off", "shadow", "use")


@dataclass(frozen=True)
class ZapConfig:
    mode: str
    # Of one Lightning Spell, at the level of the account.
    lightning_damage: float
    # The share of the full hitpoints the first Earthquake Spell takes, in percent.
    earthquake_percent: float
    # Of the air defenses that are met; their level is not read.
    air_defense_hitpoints: int


def parse_zap(section) -> ZapConfig:  # section: config._Section
    mode = section.string("mode")
    if mode not in MODES:
        raise ConfigError(f"zap.mode: must be one of {', '.join(MODES)}, got {mode!r}")
    return ZapConfig(
        mode=mode,
        lightning_damage=section.number("lightning_damage", 1, 10_000),
        earthquake_percent=section.number("earthquake_percent", 0, 100),
        air_defense_hitpoints=section.integer("air_defense_hitpoints", 1, 100_000),
    )
