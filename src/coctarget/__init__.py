"""Farming target selection and attack-side choice for Clash of Clans (pure stdlib)."""

from coctarget.attack_side import (
    DEFAULT_SIDE_CONFIG,
    KNOWN_BUILDING_KINDS,
    SIDES,
    EnemyBuilding,
    SideConfig,
    SideDecision,
    choose_attack_side,
    load_buildings_json,
)
from coctarget.models import (
    DEFAULT_TARGET_CONFIG,
    Decision,
    OwnState,
    TargetConfig,
    TargetInfo,
)
from coctarget.selector import (
    decayed_percent,
    decayed_threshold,
    evaluate_target,
    select_best_target,
)
from coctarget.validation import validate_config, validate_own_state, validate_target

__all__ = [
    "DEFAULT_SIDE_CONFIG",
    "DEFAULT_TARGET_CONFIG",
    "KNOWN_BUILDING_KINDS",
    "SIDES",
    "Decision",
    "EnemyBuilding",
    "OwnState",
    "SideConfig",
    "SideDecision",
    "TargetConfig",
    "TargetInfo",
    "choose_attack_side",
    "decayed_percent",
    "decayed_threshold",
    "evaluate_target",
    "load_buildings_json",
    "select_best_target",
    "validate_config",
    "validate_own_state",
    "validate_target",
]
