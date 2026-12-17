"""Farming target selection for Clash of Clans (pure stdlib)."""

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
    "DEFAULT_TARGET_CONFIG",
    "Decision",
    "OwnState",
    "TargetConfig",
    "TargetInfo",
    "decayed_percent",
    "decayed_threshold",
    "evaluate_target",
    "select_best_target",
    "validate_config",
    "validate_own_state",
    "validate_target",
]
