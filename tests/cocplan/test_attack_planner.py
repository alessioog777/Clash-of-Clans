"""Tests for cocplan.plan_attack and deterministic combat simulator."""

import pytest

from cocdata import load_game_data
from coclayout import Layout, Placement, compute_red_line, load_layout
from cocplan import (
    AttackPlan,
    AttackStep,
    EnemyBase,
    LootAvailable,
    choose_army,
    is_outside_red_line,
    plan_attack,
    simulate_attack,
)


@pytest.fixture(scope="module")
def game_data():
    return load_game_data()


def _th12_unlocked() -> dict[str, int]:
    return {
        "archer_queen": 49,
        "barbarian_king": 41,
        "minion_prince": 37,
        "grand_warden": 34,
        "barbarian": 8,
        "archer": 8,
        "giant": 8,
        "goblin": 7,
        "wall_breaker": 7,
        "balloon": 8,
        "wizard": 8,
        "healer": 5,
        "dragon": 7,
        "baby_dragon": 6,
        "miner": 6,
        "hog_rider": 8,
        "golem": 8,
        "witch": 5,
        "lightning_spell": 9,
        "healing_spell": 7,
        "rage_spell": 5,
        "jump_spell": 3,
        "freeze_spell": 7,
        "invisibility_spell": 4,
        "poison_spell": 6,
        "earthquake_spell": 5,
        "haste_spell": 5,
        "wall_wrecker": 3,
        "battle_blimp": 3,
        "stone_slammer": 3,
        "giant_arrow": 14,
        "healer_puppet": 14,
        "eternal_tome": 14,
        "rage_gem": 14,
        "dark_orb": 12,
        "metal_pants": 10,
        "spiky_ball": 15,
        "earthquake_boots": 12,
    }


def test_th12_war_and_farm_plans_on_part1_layouts_never_deploy_in_red_line(game_data) -> None:
    unlocked = _th12_unlocked()
    heroes_avail = {
        "archer_queen": True,
        "barbarian_king": True,
        "minion_prince": True,
        "grand_warden": True,
    }
    loot = LootAvailable(gold=800_000, elixir=800_000, dark_elixir=7_500)

    for mode in ("war", "farm"):
        army = choose_army(mode, 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
        layout = load_layout(12, mode, game_data=game_data)
        enemy = EnemyBase(layout=layout, loot=loot, attacker_levels=unlocked)
        red_line = compute_red_line(layout, game_data)

        plan = plan_attack(army, enemy, mode, game_data=game_data)
        assert isinstance(plan, AttackPlan)
        assert len(plan.candidates) == 5
        assert len(plan.steps) >= 5
        # Monotonic timestamps.
        times = [s.time_offset_seconds for s in plan.steps]
        assert times == sorted(times)
        # Candidate scores descending.
        scores = [c.score for c in plan.candidates]
        assert scores == sorted(scores, reverse=True)
        # Hard red-line invariant for every non-spell deployment.
        for step in plan.steps:
            if step.unit_kind != "spell":
                assert is_outside_red_line(step.tile, red_line), (
                    f"Deployed {step.unit} inside red line at {step.tile}"
                )
        assert 0 <= plan.simulation.stars <= 3
        assert 0.0 <= plan.simulation.destruction_percent <= 100.0


def test_more_loot_taken_when_storages_at_edge_than_in_core(game_data) -> None:
    # Small goblin farming squad tests whether exposed edge storages yield strictly more loot
    # than storages walled deep inside heavy defenses.
    loot = LootAvailable(gold=1_000_000, elixir=1_000_000, dark_elixir=10_000)
    farm_army = choose_army(
        "farm",
        7,
        {"goblin": 4, "barbarian": 4},
        60,
        0,
        False,
        {"barbarian_king": False},
        game_data=game_data,
    )

    # Core-storage base: storages enclosed behind walls + cannons at center.
    walls = tuple(
        sorted(
            {(x, 14) for x in range(14, 30)}
            | {(x, 29) for x in range(14, 30)}
            | {(14, y) for y in range(14, 30)}
            | {(29, y) for y in range(14, 30)}
        )
    )
    core_layout = Layout(
        town_hall_level=7,
        mode="farm",
        placements=(
            Placement("town_hall", 1, 20, 20, level=7),
            Placement("gold_storage", 1, 16, 16, level=11),
            Placement("elixir_storage", 1, 24, 16, level=11),
            Placement("dark_elixir_storage", 1, 16, 24, level=2),
            Placement("cannon", 1, 16, 20, level=8),
            Placement("cannon", 2, 25, 20, level=8),
            Placement("wizard_tower", 1, 20, 16, level=4),
            Placement("wizard_tower", 2, 20, 25, level=4),
        ),
        walls=walls,
    )
    # Edge-storage base: same defenses in core, storages sitting unprotected along the outer rim.
    edge_layout = Layout(
        town_hall_level=7,
        mode="farm",
        placements=(
            Placement("town_hall", 1, 20, 20, level=7),
            Placement("gold_storage", 1, 18, 2, level=11),
            Placement("elixir_storage", 1, 22, 2, level=11),
            Placement("dark_elixir_storage", 1, 14, 2, level=2),
            Placement("cannon", 1, 16, 20, level=8),
            Placement("cannon", 2, 25, 20, level=8),
            Placement("wizard_tower", 1, 20, 16, level=4),
            Placement("wizard_tower", 2, 20, 25, level=4),
        ),
        walls=walls,
    )

    plan_core = plan_attack(
        farm_army,
        EnemyBase(core_layout, loot, attacker_levels={"goblin": 4}),
        "farm",
        game_data=game_data,
    )
    plan_edge = plan_attack(
        farm_army,
        EnemyBase(edge_layout, loot, attacker_levels={"goblin": 4}),
        "farm",
        game_data=game_data,
    )

    assert (
        plan_edge.simulation.loot_taken.weighted_total
        > plan_core.simulation.loot_taken.weighted_total
    )


def test_simulator_respects_hp_and_dps_single_cannon_vs_barbarian(game_data) -> None:
    # Single Cannon L1 (DPS=7.0, range=9.0, HP=300) at (20, 20), center (21.5, 21.5).
    # Single Barbarian L1 (HP=45, DPS=9.0) at (20, 14) -> dist 7.5 <= 9.0 (in range immediately).
    # Expected kill time: 45 / 7.0 = 6.43s -> dies around 6.5s at dt=0.25s; cannon survives.
    cannon_l1 = Layout(
        town_hall_level=7,
        mode="war",
        placements=(Placement("cannon", 1, 20, 20, level=1),),
        walls=(),
    )
    enemy_l1 = EnemyBase(cannon_l1, LootAvailable(), attacker_levels={"barbarian": 1})
    step = AttackStep(0.0, "barbarian", "troop", 1, (20, 14), "Single barbarian duel.")

    res_l1 = simulate_attack([step], enemy_l1, game_data=game_data, dt=0.25)
    assert res_l1.surviving_units == 0
    assert res_l1.buildings_destroyed == 0
    expected_l1 = 45.0 / 7.0
    assert abs(res_l1.duration_seconds - expected_l1) <= 0.6

    # Cannon L10 (DPS = 64.0) kills the same Barbarian L1 in ~45 / 64 = 0.70s!
    cannon_l10 = Layout(
        town_hall_level=8,
        mode="war",
        placements=(Placement("cannon", 1, 20, 20, level=10),),
        walls=(),
    )
    enemy_l10 = EnemyBase(cannon_l10, LootAvailable(), attacker_levels={"barbarian": 1})
    res_l10 = simulate_attack([step], enemy_l10, game_data=game_data, dt=0.25)
    assert res_l10.surviving_units == 0
    expected_l10 = 45.0 / 64.0
    assert abs(res_l10.duration_seconds - expected_l10) <= 0.6
    assert res_l10.duration_seconds < res_l1.duration_seconds


def test_plan_attack_is_deterministic_and_validates_inputs(game_data) -> None:
    unlocked = _th12_unlocked()
    heroes = {"archer_queen": True, "barbarian_king": True, "grand_warden": True}
    army = choose_army("war", 12, unlocked, 280, 11, True, heroes, game_data=game_data)
    enemy = EnemyBase(
        layout=load_layout(12, "war", game_data=game_data),
        loot=LootAvailable(500_000, 500_000, 5_000),
        attacker_levels=unlocked,
    )

    a = plan_attack(army, enemy, "war", game_data=game_data)
    b = plan_attack(army, enemy, "war", game_data=game_data)
    assert a == b

    with pytest.raises(ValueError, match="mode"):
        plan_attack(army, enemy, "invalid", game_data=game_data)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="LootAvailable.gold"):
        LootAvailable(gold=-1)
