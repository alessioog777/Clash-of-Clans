"""The ``[gaps]`` and ``[edge_points]`` tables of ``config/default.toml``: what is made of
the red outline of an enemy village (``enemy_gaps``, ``enemy_edge``)."""

from dataclasses import dataclass

from cocbot.errors import ConfigError

MODES = ("off", "shadow", "use")


@dataclass(frozen=True)
class GapsConfig:
    mode: str
    # From a hole to the air defense it is good for, in tiles.
    max_distance: float
    # A smaller hole is too small to hit.
    min_tiles: int


@dataclass(frozen=True)
class EdgePointsConfig:
    mode: str
    # Points inside the edge of the measured field go out to it (``enemy_edge``).
    anchor: str = "off"
    # A refused point goes one step out before it is tried again (``attack_edge``).
    step_out: str = "off"


def parse_gaps(section) -> GapsConfig:  # section: config._Section
    mode = section.string("mode")
    if mode == "use":
        raise ConfigError(
            'gaps.mode: "use" does not exist yet (no troop is put into a gap); '
            'set it to "shadow" or "off"'
        )
    if mode not in MODES:
        raise ConfigError(f"gaps.mode: must be one of off, shadow, got {mode!r}")
    return GapsConfig(
        mode=mode,
        max_distance=section.number("max_distance", 1, 15),
        min_tiles=section.integer("min_tiles", 1, 50),
    )


def parse_edge_points(section) -> EdgePointsConfig:  # section: config._Section
    modes = {key: section.string(key) for key in ("mode", "anchor", "step_out")}
    for key, mode in modes.items():
        if mode not in MODES:
            raise ConfigError(f"edge_points.{key}: must be one of {', '.join(MODES)}, got {mode!r}")
    return EdgePointsConfig(**modes)
