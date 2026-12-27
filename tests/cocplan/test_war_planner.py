"""Tests for cocplan.war_planner (5v5, 15v15, unequal THs, determinism, table & JSON)."""

import json

import pytest

from cocplan.account import load_account_profile
from cocplan.war_planner import (
    WarEnemy,
    WarMember,
    estimate_star_probabilities,
    member_from_profile,
    plan_war,
)


def _heroes_for_th(th: int, ratio: float = 0.85) -> float:
    return ratio


def test_war_5v5_and_german_table_and_json_output():
    members = [
        WarMember("Alice", 13, 0.90, army_strength=92.0),
        WarMember("Bob", 12, 0.85, army_strength=88.0),
        WarMember("Clara", 12, 0.80, army_strength=84.0),
        WarMember("David", 11, 0.85, army_strength=82.0),
        WarMember("Eva", 10, 0.80, army_strength=78.0),
    ]
    enemies = [
        WarEnemy(1, 13, layout_score=72.0),
        WarEnemy(2, 12, layout_score=65.0),
        WarEnemy(3, 12, layout_score=58.0),
        WarEnemy(4, 11, layout_score=50.0),
        WarEnemy(5, 10, layout_score=45.0),
    ]

    plan = plan_war(members, enemies)

    assert len(plan.assignments) == 10  # 5 members x 2 attacks
    assert plan.max_possible_stars == 15
    assert 11.0 <= plan.expected_total_stars <= 15.0

    # Every member uses 2 attacks on 2 distinct enemy bases
    for m in members:
        hits = [a for a in plan.assignments if a.member_name == m.name]
        assert len(hits) == 2
        assert {h.attack_number for h in hits} == {1, 2}
        assert len({h.enemy_position for h in hits}) == 2

    # German table output contains header, all members, and expected stars
    table = plan.format_table_de()
    assert "Clankrieg-Plan (5v5)" in table
    assert "Mitglied" in table and "Ziel 1" in table and "Ziel 2" in table
    for m in members:
        assert m.name in table

    # JSON output is valid and matches structure
    payload = json.loads(plan.to_json())
    assert payload["max_possible_stars"] == 15
    assert payload["expected_total_stars"] == plan.expected_total_stars
    assert len(payload["assignments"]) == 10


def test_war_15v15_scales_cleanly_and_uses_all_30_attacks():
    ths = [15, 15, 14, 14, 14, 13, 13, 13, 12, 12, 12, 11, 11, 10, 10]
    members = [
        WarMember(f"Spieler{i:02d}", th, _heroes_for_th(th, 0.80), army_strength=85.0)
        for i, th in enumerate(ths, start=1)
    ]
    enemies = [
        WarEnemy(i, th, layout_score=55.0 + (i % 5) * 4.0) for i, th in enumerate(ths, start=1)
    ]

    plan = plan_war(members, enemies)

    assert len(plan.assignments) == 30
    assert plan.max_possible_stars == 45
    assert plan.expected_total_stars > 35.0
    # Every enemy base is covered by at least one attack
    covered_positions = {a.enemy_position for a in plan.assignments}
    assert covered_positions == set(range(1, 16))
    # Cleanup attacks appear in wave 2
    wave2 = [a for a in plan.assignments if a.attack_number == 2]
    assert len(wave2) == 15
    assert all(a.role == "cleanup" for a in wave2)


def test_unequal_th_distribution_prioritizes_safe_triples_and_th_snipes():
    # Mismatch: our clan has 3x TH12 + 2x TH9 against 2x TH14 + 3x TH11.
    # Optimal Wave 1: TH12s take safe 3-stars on the 3x TH11s; TH9s TH-snipe the 2x TH14s for 1*!
    # Wave 2: TH12s clean up the TH14 bases to push them higher!
    members = [
        WarMember("Top1", 12, 0.90, army_strength=90.0),
        WarMember("Top2", 12, 0.90, army_strength=90.0),
        WarMember("Top3", 12, 0.90, army_strength=90.0),
        WarMember("Low1", 9, 0.85, army_strength=80.0),
        WarMember("Low2", 9, 0.85, army_strength=80.0),
    ]
    enemies = [
        WarEnemy(1, 14, layout_score=75.0),
        WarEnemy(2, 14, layout_score=75.0),
        WarEnemy(3, 11, layout_score=50.0),
        WarEnemy(4, 11, layout_score=50.0),
        WarEnemy(5, 11, layout_score=50.0),
    ]

    plan = plan_war(members, enemies)
    wave1 = {a.member_name: a for a in plan.assignments if a.attack_number == 1}

    # All 3 TH12 members hit TH11 bases as safe 3-star targets in Wave 1
    for top in ("Top1", "Top2", "Top3"):
        assert wave1[top].enemy_town_hall == 11
        assert wave1[top].role == "triple"
        assert wave1[top].star_probabilities.p3 >= 0.85

    # Both TH9 members take TH-snipes on the high TH14 bases in Wave 1
    for low in ("Low1", "Low2"):
        assert wave1[low].enemy_town_hall == 14
        assert wave1[low].role == "th_snipe"

    # Wave 2 cleanup from TH12s targets the open TH14 bases (highest marginal star gain!)
    wave2_top = [
        a for a in plan.assignments if a.attack_number == 2 and a.member_name.startswith("Top")
    ]
    assert sum(1 for a in wave2_top if a.enemy_town_hall == 14) >= 2


def test_war_planner_is_completely_deterministic_and_supports_profile_and_simulator():
    profile = load_account_profile("example_th12.json")
    m1 = member_from_profile("MainTH12", profile)
    assert m1.town_hall == 12
    assert 0.0 < m1.army_strength <= 100.0

    members = [
        m1,
        WarMember("Mate2", 12, {"archer_queen": 60, "barbarian_king": 55}, army_strength=86.0),
        WarMember("Mate3", 11, 0.80, army_strength=82.0),
    ]
    enemies = [
        WarEnemy(1, 12, layout_score=70.0),
        WarEnemy(2, 12, layout_score=55.0),
        WarEnemy(3, 11, layout_score=45.0),
    ]

    plan_a = plan_war(members, enemies)
    plan_b = plan_war(members, enemies)
    assert plan_a == plan_b
    assert plan_a.to_json() == plan_b.to_json()
    assert plan_a.format_table_de() == plan_b.format_table_de()

    # Optional simulator calibration (PR 43) runs cleanly and deterministically
    cal_plan = plan_war(members, enemies, calibrate_with_simulator=True)
    assert cal_plan.calibrated_with_simulator is True
    assert -0.35 <= cal_plan.calibration_offset <= 0.35

    # Star probabilities respond monotonically to layout score and TH difference
    strong_layout = estimate_star_probabilities(m1, WarEnemy(1, 12, layout_score=90.0))
    weak_layout = estimate_star_probabilities(m1, WarEnemy(1, 12, layout_score=20.0))
    assert weak_layout.expected_stars > strong_layout.expected_stars
    assert (
        abs((strong_layout.p0 + strong_layout.p1 + strong_layout.p2 + strong_layout.p3) - 1.0)
        < 1e-9
    )


def test_war_planner_boundary_validation():
    m = WarMember("A", 12, 0.8, 80.0)
    e = WarEnemy(1, 12)
    with pytest.raises(ValueError, match="members"):
        plan_war([], [e])
    with pytest.raises(ValueError, match="enemies"):
        plan_war([m], [])
    with pytest.raises(ValueError, match="duplicate"):
        plan_war([m, m], [e])
    with pytest.raises(ValueError, match="duplicate"):
        plan_war([m], [e, e])
    with pytest.raises(ValueError, match="army_strength"):
        WarMember("Bad", 12, 0.8, 150.0)
    with pytest.raises(ValueError, match="layout_score"):
        WarEnemy(1, 12, layout_score=120.0)
