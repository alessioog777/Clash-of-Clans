"""The ``[attack]`` table of ``config/default.toml``: the files of an attack and its trials."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AttackConfig:
    layout_file: Path
    battle_file: Path
    plan_file: Path
    trial_file: Path | None
    # The Battle Blimp against the Stone Slammer (``siege_trial``), and the plan it is for.
    siege_trial: bool
    siege_trial_plan: str
    min_loot: int
    reward_file: Path


def parse_attack(section) -> AttackConfig:  # section: config._Section
    return AttackConfig(
        layout_file=section.path("layout_file"),
        battle_file=section.path("battle_file"),
        plan_file=section.path("plan_file"),
        trial_file=section.path("trial_file") if section._table["trial_file"] != "" else None,
        siege_trial=section.boolean("siege_trial"),
        siege_trial_plan=section.string("siege_trial_plan"),
        min_loot=section.integer("min_loot", 0, 100_000_000),
        reward_file=section.path("reward_file"),
    )
