"""Data models and boundary validation for attack-side selection (pure stdlib).

Target-type classifications (air vs. ground) are verified against the Clash of
Clans Fandom Wiki (2026-12-22):
- Air Defense: Air only (https://clashofclans.fandom.com/wiki/Air_Defense/Home_Village)
- Air Sweeper: Air only (https://clashofclans.fandom.com/wiki/Air_Sweeper)
- Archer Tower: Ground & Air (https://clashofclans.fandom.com/wiki/Archer_Tower/Home_Village)
- Wizard Tower: Ground & Air (https://clashofclans.fandom.com/wiki/Wizard_Tower)
- Inferno Tower: Ground & Air in both Single and Multi modes
  (https://clashofclans.fandom.com/wiki/Inferno_Tower/Home_Village)
- X-Bow: Ground mode or Ground & Air mode; counted conservatively as Ground & Air
  (https://clashofclans.fandom.com/wiki/X-Bow/Home_Village)
- Eagle Artillery: Ground & Air (https://clashofclans.fandom.com/wiki/Eagle_Artillery)
- Clan Castle: Ground & Air (defending troops can target ground and/or air;
  https://clashofclans.fandom.com/wiki/Clan_Castle)
- Hidden Tesla: Ground & Air (https://clashofclans.fandom.com/wiki/Hidden_Tesla/Home_Village)
- Scattershot: Ground & Air (https://clashofclans.fandom.com/wiki/Scattershot)
- Monolith: Ground & Air (https://clashofclans.fandom.com/wiki/Monolith)
- Cannon: Ground only (https://clashofclans.fandom.com/wiki/Cannon/Home_Village)
- Mortar: Ground only (https://clashofclans.fandom.com/wiki/Mortar)
- Bomb Tower: Ground only (https://clashofclans.fandom.com/wiki/Bomb_Tower/Home_Village)
"""

import math
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "ARMY_TYPES",
    "BOARD_MAX",
    "BOARD_MIN",
    "DEFAULT_SIDE_CONFIG",
    "DEFENSE_TARGET_TYPES",
    "GOALS",
    "KNOWN_BUILDING_KINDS",
    "SIDES",
    "STORAGE_KINDS",
    "ArmyType",
    "EnemyBuilding",
    "GoalType",
    "Side",
    "SideConfig",
    "SideDecision",
    "TargetDomain",
]

Side = Literal["sw", "se", "nw", "ne"]
ArmyType = Literal["air", "ground"]
GoalType = Literal["stars", "loot"]
TargetDomain = Literal["air", "ground", "ground_and_air"]

BOARD_MIN: float = 0.0
BOARD_MAX: float = 44.0
SIDES: tuple[Side, ...] = ("sw", "se", "nw", "ne")
ARMY_TYPES: frozenset[str] = frozenset({"air", "ground"})
GOALS: frozenset[str] = frozenset({"stars", "loot"})

STORAGE_KINDS: frozenset[str] = frozenset({"gold_storage", "elixir_storage", "dark_elixir_storage"})

DEFENSE_TARGET_TYPES: dict[str, TargetDomain] = {
    "air_defense": "air",
    "air_sweeper": "air",
    "archer_tower": "ground_and_air",
    "wizard_tower": "ground_and_air",
    "inferno_tower": "ground_and_air",
    "x_bow": "ground_and_air",
    "eagle_artillery": "ground_and_air",
    "clan_castle": "ground_and_air",
    "hidden_tesla": "ground_and_air",
    "scattershot": "ground_and_air",
    "monolith": "ground_and_air",
    "cannon": "ground",
    "mortar": "ground",
    "bomb_tower": "ground",
}

KNOWN_BUILDING_KINDS: frozenset[str] = (
    frozenset({"town_hall"}) | STORAGE_KINDS | frozenset(DEFENSE_TARGET_TYPES)
)


def _require_finite_number(
    value: object,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strict_min: bool = False,
) -> float:
    if type(value) is bool or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number, got {value!r}")
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field_name} must be a finite number, got {value!r}") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    if min_value is not None:
        if strict_min and num <= min_value:
            raise ValueError(f"{field_name} must be > {min_value}, got {num!r}")
        if not strict_min and num < min_value:
            raise ValueError(f"{field_name} must be >= {min_value}, got {num!r}")
    if max_value is not None and num > max_value:
        raise ValueError(f"{field_name} must be <= {max_value}, got {num!r}")
    return num


@dataclass(frozen=True, slots=True)
class EnemyBuilding:
    """Detected center position of one enemy building in 44x44 tile coordinates.

    Coordinates follow the bot's diamond layout: ``(0, 0)`` is the top corner,
    ``(44, 0)`` right, ``(0, 44)`` left, ``(44, 44)`` bottom; sides are
    ``"nw"`` (``tx=0``), ``"ne"`` (``ty=0``), ``"sw"`` (``ty=44``), and
    ``"se"`` (``tx=44``).
    """

    kind: str
    tx: float
    ty: float
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in KNOWN_BUILDING_KINDS:
            raise ValueError(
                f"EnemyBuilding.kind must be one of {sorted(KNOWN_BUILDING_KINDS)}, "
                f"got {self.kind!r}"
            )
        tx_val = _require_finite_number(
            self.tx, "EnemyBuilding.tx", min_value=BOARD_MIN, max_value=BOARD_MAX
        )
        ty_val = _require_finite_number(
            self.ty, "EnemyBuilding.ty", min_value=BOARD_MIN, max_value=BOARD_MAX
        )
        conf_val = _require_finite_number(
            self.confidence, "EnemyBuilding.confidence", min_value=0.0, max_value=1.0
        )
        object.__setattr__(self, "tx", tx_val)
        object.__setattr__(self, "ty", ty_val)
        object.__setattr__(self, "confidence", conf_val)


@dataclass(frozen=True, slots=True)
class SideConfig:
    """All weights, corridor parameters, and safety thresholds for side selection."""

    army_type: ArmyType = "air"
    goal: GoalType = "stars"
    min_confidence: float = 0.6
    min_margin: float = 5.0
    default_side: Side = "sw"
    corridor_width: float = 16.0
    corridor_past_target: float = 0.0
    town_hall_weight: float = 100.0
    loot_weight: float = 100.0
    gold_storage_weight: float = 1.0
    elixir_storage_weight: float = 1.0
    dark_elixir_storage_weight: float = 1.5
    air_defense_weight: float = 20.0
    air_sweeper_weight: float = 10.0
    eagle_artillery_weight: float = 14.0
    inferno_tower_weight: float = 12.0
    scattershot_weight: float = 12.0
    monolith_weight: float = 12.0
    clan_castle_weight: float = 10.0
    x_bow_weight: float = 8.0
    wizard_tower_weight: float = 7.0
    bomb_tower_weight: float = 7.0
    archer_tower_weight: float = 6.0
    hidden_tesla_weight: float = 6.0
    cannon_weight: float = 6.0
    mortar_weight: float = 6.0

    def __post_init__(self) -> None:
        if type(self.army_type) is not str or self.army_type not in ARMY_TYPES:
            raise ValueError(
                f"SideConfig.army_type must be one of {sorted(ARMY_TYPES)}, got {self.army_type!r}"
            )
        if type(self.goal) is not str or self.goal not in GOALS:
            raise ValueError(f"SideConfig.goal must be one of {sorted(GOALS)}, got {self.goal!r}")
        if type(self.default_side) is not str or self.default_side not in SIDES:
            raise ValueError(
                f"SideConfig.default_side must be one of {SIDES}, got {self.default_side!r}"
            )
        _require_finite_number(
            self.min_confidence, "SideConfig.min_confidence", min_value=0.0, max_value=1.0
        )
        _require_finite_number(self.min_margin, "SideConfig.min_margin", min_value=0.0)
        _require_finite_number(
            self.corridor_width, "SideConfig.corridor_width", min_value=0.0, strict_min=True
        )
        _require_finite_number(
            self.corridor_past_target, "SideConfig.corridor_past_target", min_value=0.0
        )
        _require_finite_number(
            self.town_hall_weight, "SideConfig.town_hall_weight", min_value=0.0, strict_min=True
        )
        _require_finite_number(
            self.loot_weight, "SideConfig.loot_weight", min_value=0.0, strict_min=True
        )
        for fname in (
            "gold_storage_weight",
            "elixir_storage_weight",
            "dark_elixir_storage_weight",
            "air_defense_weight",
            "air_sweeper_weight",
            "eagle_artillery_weight",
            "inferno_tower_weight",
            "scattershot_weight",
            "monolith_weight",
            "clan_castle_weight",
            "x_bow_weight",
            "wizard_tower_weight",
            "bomb_tower_weight",
            "archer_tower_weight",
            "hidden_tesla_weight",
            "cannon_weight",
            "mortar_weight",
        ):
            _require_finite_number(getattr(self, fname), f"SideConfig.{fname}", min_value=0.0)

    def defense_weight(self, kind: str) -> float:
        """Return configured threat weight for a known defense ``kind``."""
        return float(getattr(self, f"{kind}_weight"))

    def storage_weight(self, kind: str) -> float:
        """Return configured priority weight for a storage ``kind``."""
        return float(getattr(self, f"{kind}_weight"))


@dataclass(frozen=True, slots=True)
class SideDecision:
    """Result of evaluating all four deployment edges for an enemy village."""

    side: Side
    order: tuple[Side, Side, Side, Side]
    scores: dict[Side, float]
    reason: str
    used_default: bool


DEFAULT_SIDE_CONFIG = SideConfig()
