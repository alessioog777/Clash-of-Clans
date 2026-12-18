"""Upgrade planner, army selector, and attack planner for Clash of Clans Home Village."""

from cocplan.army_choice import (
    ArmyCandidateSummary,
    ArmyChoice,
    ArmyMode,
    choose_army,
)
from cocplan.attack_models import (
    AttackMode,
    AttackPlan,
    AttackStep,
    EnemyBase,
    LootAvailable,
    RankedAttackPlan,
    SimulationResult,
    UnitKind,
)
from cocplan.attack_planner import is_outside_red_line, plan_attack
from cocplan.attack_sim import simulate_attack
from cocplan.config import (
    DEFAULT_PLANNER_CONFIG,
    DEFAULT_PRIORITY_GROUPS,
    DEFAULT_STORAGE_BY_RESOURCE,
    PlannerConfig,
)
from cocplan.menu_config import (
    DEFAULT_DECO_ONLY_IDS,
    DEFAULT_MENU_DECISION_CONFIG,
    DEFAULT_MENU_PRIORITY_TIERS,
    MenuDecisionConfig,
)
from cocplan.menu_engine import decide_menu_upgrade
from cocplan.menu_models import (
    EntityKind,
    MenuDecisionResult,
    MenuResource,
    MenuRow,
    MenuRowKind,
    MenuSnapshot,
    NoDecision,
    ResolvedEntity,
    SkippedRow,
    SpendResource,
    UpgradeDecision,
)
from cocplan.menu_resolver import normalize_german_name, resolve_menu_name
from cocplan.models import ActiveUpgrade, BuildingInstance, UpgradeChoice, VillageState
from cocplan.planner import next_upgrades, plan_upgrades

__all__ = [
    "DEFAULT_DECO_ONLY_IDS",
    "DEFAULT_MENU_DECISION_CONFIG",
    "DEFAULT_MENU_PRIORITY_TIERS",
    "DEFAULT_PLANNER_CONFIG",
    "DEFAULT_PRIORITY_GROUPS",
    "DEFAULT_STORAGE_BY_RESOURCE",
    "ActiveUpgrade",
    "ArmyCandidateSummary",
    "ArmyChoice",
    "ArmyMode",
    "AttackMode",
    "AttackPlan",
    "AttackStep",
    "BuildingInstance",
    "EnemyBase",
    "EntityKind",
    "LootAvailable",
    "MenuDecisionConfig",
    "MenuDecisionResult",
    "MenuResource",
    "MenuRow",
    "MenuRowKind",
    "MenuSnapshot",
    "NoDecision",
    "PlannerConfig",
    "RankedAttackPlan",
    "ResolvedEntity",
    "SimulationResult",
    "SkippedRow",
    "SpendResource",
    "UnitKind",
    "UpgradeChoice",
    "UpgradeDecision",
    "VillageState",
    "choose_army",
    "decide_menu_upgrade",
    "is_outside_red_line",
    "next_upgrades",
    "normalize_german_name",
    "plan_attack",
    "plan_upgrades",
    "resolve_menu_name",
    "simulate_attack",
]
