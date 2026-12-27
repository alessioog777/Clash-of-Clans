"""Pure data models for Clash of Clans Home Village defensive base layouts.

Home Village buildable map geometry:
- Inner buildable area is a 44x44 tile grid (coordinates 0..43 on both axes).
- Buildings do NOT require 1-tile spacing between each other in Clash of Clans,
  though leaving 1-2 tile gaps disrupts Electro Dragon chain lightning and
  creates 2x2 pockets for traps.
- Buildings and walls cannot overlap and cannot extend outside 0..43.
- The deployment red-line border covers every tile occupied by a building or
  wall plus its 1-tile Chebyshev margin (traps do NOT expand the red line).
"""

from dataclasses import dataclass
from typing import Any, Literal

GRID_SIZE = 44
LayoutMode = Literal["war", "farm"]
VALID_LAYOUT_MODES: frozenset[str] = frozenset({"war", "farm"})


@dataclass(frozen=True, slots=True)
class Placement:
    """A single placed non-wall building or trap on the 44x44 village grid.

    ``(x, y)`` is the top-left tile coordinate; an entity with footprint
    ``(w, h)`` occupies tiles ``[x, x + w) x [y, y + h)``.
    """

    entity_id: str
    instance: int
    x: int
    y: int
    level: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.entity_id, str) or not self.entity_id:
            raise ValueError(f"Placement.entity_id must be a non-empty str, got {self.entity_id!r}")
        if type(self.instance) is not int or self.instance < 1:
            raise ValueError(f"Placement.instance must be an int >= 1, got {self.instance!r}")
        if type(self.x) is not int or type(self.y) is not int:
            raise ValueError(
                f"Placement coordinates (x, y) must be ints, got ({self.x!r}, {self.y!r})"
            )
        if self.level is not None and (type(self.level) is not int or self.level < 1):
            raise ValueError(f"Placement.level must be an int >= 1 or None, got {self.level!r}")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.entity_id,
            "instance": self.instance,
            "x": self.x,
            "y": self.y,
        }
        if self.level is not None:
            payload["level"] = self.level
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Placement":
        return cls(
            entity_id=raw["id"],
            instance=raw["instance"],
            x=raw["x"],
            y=raw["y"],
            level=raw.get("level"),
        )


@dataclass(frozen=True, slots=True)
class Layout:
    """Complete Home Village layout for a specific Town Hall level and mode."""

    town_hall_level: int
    mode: LayoutMode
    placements: tuple[Placement, ...]
    walls: tuple[tuple[int, int], ...]
    seed: int = 0
    notes: str = ""

    def __post_init__(self) -> None:
        if type(self.town_hall_level) is not int or self.town_hall_level < 1:
            raise ValueError(
                f"Layout.town_hall_level must be an int >= 1, got {self.town_hall_level!r}"
            )
        if self.mode not in VALID_LAYOUT_MODES:
            raise ValueError(f"Layout.mode must be 'war' or 'farm', got {self.mode!r}")
        if type(self.seed) is not int:
            raise ValueError(f"Layout.seed must be an int, got {self.seed!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "town_hall_level": self.town_hall_level,
            "mode": self.mode,
            "seed": self.seed,
            "notes": self.notes,
            "placements": [p.to_dict() for p in self.placements],
            "walls": [[x, y] for x, y in self.walls],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Layout":
        return cls(
            town_hall_level=raw["town_hall_level"],
            mode=raw["mode"],
            seed=raw.get("seed", 0),
            notes=raw.get("notes", ""),
            placements=tuple(Placement.from_dict(item) for item in raw["placements"]),
            walls=tuple((int(pair[0]), int(pair[1])) for pair in raw["walls"]),
        )


@dataclass(frozen=True, slots=True)
class CoverageMap:
    """44x44 per-tile defense DPS and defense-count heat maps (ground & air)."""

    ground_dps: tuple[tuple[float, ...], ...]
    air_dps: tuple[tuple[float, ...], ...]
    splash_ground_dps: tuple[tuple[float, ...], ...]
    splash_air_dps: tuple[tuple[float, ...], ...]
    ground_count: tuple[tuple[int, ...], ...]
    air_count: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class ScoreWeights:
    """Configurable term weights for defensive layout evaluation.

    Every term is normalized to roughly [0, 100] before weighting, so the
    resulting weighted score reflects clear, explainable priorities.
    """

    # Ground + air defense coverage density & balance across the base.
    defense_coverage: float
    # Town Hall wall-layer depth, centrality, and covering defenses.
    town_hall_protection: float
    # Gold, Elixir, and Dark Elixir storage wall depth & defense coverage.
    storage_protection: float
    # Clan Castle and high-value core defense depth & mutual coverage.
    core_defense_protection: float
    # Closed wall compartments, multi-layering, and wall efficiency.
    wall_structure: float
    # Outer trash ring continuity, no interior red-line spawn gaps, no free edge buildings.
    funnelling_and_edge: float
    # Trap placement synergy (2x2 giant bombs, air traps near ADs, springs between defenses).
    trap_synergy: float
    # Anti-3-star meta heuristics (anti-air spread, anti-QC threat separation, anti-hybrid splash).
    anti_3_star_meta: float

    def __post_init__(self) -> None:
        for fname in (
            "defense_coverage",
            "town_hall_protection",
            "storage_protection",
            "core_defense_protection",
            "wall_structure",
            "funnelling_and_edge",
            "trap_synergy",
            "anti_3_star_meta",
        ):
            val = getattr(self, fname)
            if type(val) not in (int, float) or val < 0:
                raise ValueError(f"ScoreWeights.{fname} must be a non-negative number, got {val!r}")


# War (Anti-3-Star): Town Hall & Clan Castle protection + core defenses + anti-3-star lead.
DEFAULT_WAR_WEIGHTS = ScoreWeights(
    defense_coverage=0.14,
    town_hall_protection=0.22,
    storage_protection=0.06,
    core_defense_protection=0.16,
    wall_structure=0.14,
    funnelling_and_edge=0.08,
    trap_synergy=0.08,
    anti_3_star_meta=0.12,
)

# Farming (Resource Protection): Storages deeply protected first, TH secondary.
DEFAULT_FARM_WEIGHTS = ScoreWeights(
    defense_coverage=0.14,
    town_hall_protection=0.06,
    storage_protection=0.28,
    core_defense_protection=0.14,
    wall_structure=0.14,
    funnelling_and_edge=0.08,
    trap_synergy=0.08,
    anti_3_star_meta=0.08,
)


@dataclass(frozen=True, slots=True)
class ScoreBreakdown:
    """Explainable layout score with weighted term contributions and raw metrics."""

    total: float
    mode: LayoutMode
    terms: dict[str, float]
    raw_scores: dict[str, float]
    raw_metrics: dict[str, float]
    explanations: tuple[str, ...]
