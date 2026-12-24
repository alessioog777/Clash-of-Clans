"""The ``[opponent]`` table of ``config/default.toml``: which villages are attacked."""

from dataclasses import dataclass

from cocbot.errors import ConfigError

MODES = ("off", "shadow", "use")


@dataclass(frozen=True)
class OpponentConfig:
    mode: str
    # So many villages of a search only a good one is attacked.
    good_first: int
    # Gold plus elixir from which a middle one is attacked at once; 0 = never.
    rich_loot: int
    # A good village whose eagle artillery is loaded only counts as a middle one.
    avoid_loaded_eagle: bool = False


def parse_opponent(section) -> OpponentConfig:  # section: config._Section
    mode = section.string("mode")
    if mode not in MODES:
        raise ConfigError(f"opponent.mode: must be one of {', '.join(MODES)}, got {mode!r}")
    return OpponentConfig(
        mode=mode,
        good_first=section.integer("good_first", 0, 61),
        rich_loot=section.integer("rich_loot", 0, 100_000_000),
        avoid_loaded_eagle=section.boolean("avoid_loaded_eagle"),
    )
