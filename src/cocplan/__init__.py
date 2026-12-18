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
from cocplan.models import ActiveUpgrade, BuildingInstance, UpgradeChoice, VillageState
from cocplan.planner import next_upgrades, plan_upgrades

__all__ = [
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
    "LootAvailable",
    "PlannerConfig",
    "RankedAttackPlan",
    "SimulationResult",
    "UnitKind",
    "UpgradeChoice",
    "VillageState",
    "choose_army",
    "is_outside_red_line",
    "next_upgrades",
    "plan_attack",
    "plan_upgrades",
    "simulate_attack",
]
