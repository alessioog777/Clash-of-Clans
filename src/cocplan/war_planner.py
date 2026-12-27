"""Deterministic Clan War attack planner maximizing total expected stars.

Star-probability model (transparent and documented):
- Inputs per (member, enemy) pair:
  - ``th_diff = member.town_hall - enemy.town_hall`` (positive = dip, negative = reach).
  - ``hero_ratio`` in ``[0, 1]``: average hero level divided by TH max hero levels in ``cocdata``.
  - ``army_ratio`` in ``[0, 1]``: ``member.army_strength / 100`` (from ``choose_army``).
  - ``layout_factor`` in ``[-1, +1]``: ``(enemy.layout_score - 50) / 50`` (0 if unknown).
- Power index:
  ``power = 1.35 * th_diff + 1.10 * (hero_ratio - 0.70) + 0.90 * (army_ratio - 0.70)
            - 0.55 * layout_factor + calibration_offset``
- Logistic cumulative probabilities:
  - ``P(>= 3 stars) = sigmoid(2.2 * (power - 0.25))``
  - ``P(>= 2 stars) = sigmoid(2.2 * (power + 0.85))``
  - ``P(>= 1 star)  = sigmoid(2.4 * (power + 2.30))``
  - For TH-snipe reaches (``th_diff <= -2`` and ``member.town_hall >= 9``), a dedicated
    Town Hall snipe gives a realistic 1-star floor (``0.35..0.75``) while 3-star remains ~0.
- Wave 1 uses exact maximum-weight bipartite matching (Hungarian algorithm) prioritizing safe
  3-star hits first and Town Hall snipes on unreachable high bases.
- Wave 2 greedily assigns second attacks to maximize exact marginal expected star gain
  ``E[max(D_base, P_attack)] - E[D_base]`` (cleanup), enforcing no repeat target per member.
"""

import math
from collections.abc import Sequence

from cocdata import GameData, load_game_data
from coclayout import load_layout, score_layout
from cocplan.account import AccountProfile
from cocplan.army_choice import choose_army
from cocplan.attack_models import EnemyBase, LootAvailable
from cocplan.attack_planner import plan_attack
from cocplan.war_models import (
    ROLE_DE,
    AttackAssignment,
    AttackRole,
    StarProbabilities,
    WarEnemy,
    WarMember,
    WarPlan,
)

__all__ = [
    "AttackAssignment",
    "AttackRole",
    "StarProbabilities",
    "WarEnemy",
    "WarMember",
    "WarPlan",
    "estimate_star_probabilities",
    "member_from_profile",
    "plan_war",
]


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _hero_ratio(member: WarMember, gd: GameData) -> float:
    if isinstance(member.hero_levels, (int, float)):
        return float(member.hero_levels)
    th_lim = gd.town_hall_limits.get(member.town_hall)
    if th_lim is None:
        return 0.7 if member.hero_levels else 0.5
    unlocked_heroes = {
        hid: lim.max_level for hid, lim in th_lim.heroes.items() if lim.max_count > 0
    }
    if not unlocked_heroes:
        return 1.0
    ratios = [
        min(1.0, member.hero_levels.get(hid, 0) / max(1, max_lvl))
        for hid, max_lvl in unlocked_heroes.items()
    ]
    return sum(ratios) / len(ratios)


def member_from_profile(
    name: str,
    profile: AccountProfile,
    *,
    game_data: GameData | None = None,
) -> WarMember:
    """Create a ``WarMember`` from an ``AccountProfile`` using ``choose_army('war', ...)``."""
    gd = load_game_data() if game_data is None else game_data
    army = choose_army(
        mode="war",
        town_hall=profile.town_hall_level,
        unlocked=profile.unlocked_army_levels(),
        camp_capacity=profile.camp_capacity(gd),
        spell_capacity=profile.spell_capacity(),
        siege_available=profile.siege_available(),
        heroes_available=profile.heroes_available(),
        game_data=gd,
    )
    ready_heroes = {
        hid: (h.level if h.status == "ready" else 0) for hid, h in profile.heroes.items()
    }
    return WarMember(
        name=name,
        town_hall=profile.town_hall_level,
        hero_levels=ready_heroes,
        army_strength=army.score,
    )


def estimate_star_probabilities(
    member: WarMember,
    enemy: WarEnemy,
    *,
    calibration_offset: float = 0.0,
    game_data: GameData | None = None,
) -> StarProbabilities:
    """Estimate discrete 0/1/2/3-star probabilities from TH diff, heroes, army, and layout."""
    gd = load_game_data() if game_data is None else game_data
    th_diff = member.town_hall - enemy.town_hall
    h_ratio = _hero_ratio(member, gd)
    a_ratio = float(member.army_strength) / 100.0
    layout_factor = 0.0 if enemy.layout_score is None else (float(enemy.layout_score) - 50.0) / 50.0

    power = (
        1.35 * th_diff
        + 1.10 * (h_ratio - 0.70)
        + 0.90 * (a_ratio - 0.70)
        - 0.55 * layout_factor
        + calibration_offset
    )

    p_ge3 = _sigmoid(2.2 * (power - 0.25))
    p_ge2 = max(p_ge3, _sigmoid(2.2 * (power + 0.85)))
    p_ge1 = max(p_ge2, _sigmoid(2.4 * (power + 2.30)))

    # Dedicated TH snipe (Blimp / Sneaky) gives a realistic 1-star floor on high reaches.
    if th_diff <= -2 and member.town_hall >= 9:
        snipe_floor = max(0.35, min(0.75, 0.72 + 0.12 * (th_diff + 2) + 0.15 * (a_ratio - 0.70)))
        p_ge1 = max(p_ge1, snipe_floor)

    p3 = p_ge3
    p2 = max(0.0, p_ge2 - p_ge3)
    p1 = max(0.0, p_ge1 - p_ge2)
    p0 = max(0.0, 1.0 - p_ge1)
    expected = p1 + 2.0 * p2 + 3.0 * p3

    if p3 >= 0.65:
        role: AttackRole = "triple"
    elif th_diff <= -2 and p_ge2 < 0.35:
        role = "th_snipe"
    elif p_ge2 >= 0.55:
        role = "two_star"
    else:
        role = "th_snipe"
    return StarProbabilities(p0=p0, p1=p1, p2=p2, p3=p3, expected_stars=expected, role=role)


def _calibrate_with_simulator(members: Sequence[WarMember], gd: GameData) -> float:
    """Compute a small bounded power offset using PR 43 battle simulator on packaged war layouts."""
    for th in sorted({m.town_hall for m in members}, reverse=True):
        try:
            layout = load_layout(th, "war", game_data=gd)
        except FileNotFoundError:
            continue
        l_score = score_layout(layout, game_data=gd).total
        rep = next(m for m in members if m.town_hall == th)
        max_lab = gd.town_hall_limits[th].buildings["laboratory"].max_level
        unlocked: dict[str, int] = {}
        for tid, troop in gd.troops.items():
            if not troop.is_super and (troop.unlock_town_hall or 1) <= th:
                lvls = [lv.level for lv in troop.levels if lv.laboratory_required <= max_lab]
                if lvls:
                    unlocked[tid] = max(lvls)
        for sid, sp in gd.spells.items():
            if (sp.unlock_town_hall or 1) <= th:
                lvls = [lv.level for lv in sp.levels if lv.laboratory_required <= max_lab]
                if lvls:
                    unlocked[sid] = max(lvls)
        for hid, lim in gd.town_hall_limits[th].heroes.items():
            if lim.max_count > 0:
                unlocked[hid] = lim.max_level
        camp_lim = gd.town_hall_limits[th].buildings["army_camp"]
        camp_hs = gd.buildings["army_camp"].get_level(camp_lim.max_level).housing_space or 50
        army = choose_army(
            "war",
            th,
            unlocked,
            camp_lim.max_count * camp_hs,
            11 if th >= 10 else 6,
            th >= 12,
            {h: True for h in gd.town_hall_limits[th].heroes},
            game_data=gd,
        )
        enemy_base = EnemyBase(layout=layout, loot=LootAvailable(500_000, 500_000, 5_000))
        sim_stars = float(plan_attack(army, enemy_base, mode="war", game_data=gd).simulation.stars)
        model_exp = estimate_star_probabilities(
            rep, WarEnemy(1, th, layout_score=l_score), game_data=gd
        ).expected_stars
        return round(max(-0.35, min(0.35, 0.25 * (sim_stars - model_exp))), 4)
    return 0.0


def _combine_cdf(
    base_cdf: tuple[float, float, float, float],
    atk_cdf: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    return (base_cdf[0] * atk_cdf[0], base_cdf[1] * atk_cdf[1], base_cdf[2] * atk_cdf[2], 1.0)


def _expected_from_cdf(cdf: tuple[float, float, float, float]) -> float:
    return (1.0 - cdf[0]) + (1.0 - cdf[1]) + (1.0 - cdf[2])


def _hungarian_max_weight(weights: list[list[float]]) -> list[int]:
    """Solve rectangular maximum-weight bipartite matching via O(N^3) Hungarian algorithm."""
    n_rows = len(weights)
    n_cols = len(weights[0]) if n_rows else 0
    size = max(n_rows, n_cols)
    max_w = max((w for row in weights for w in row), default=0.0)
    cost = [[max_w] * size for _ in range(size)]
    for i in range(n_rows):
        for j in range(n_cols):
            cost[i][j] = max_w - weights[i][j]

    u = [0.0] * (size + 1)
    v = [0.0] * (size + 1)
    p = [0] * (size + 1)
    way = [0] * (size + 1)

    for i in range(1, size + 1):
        p[0] = i
        j0 = 0
        minv = [math.inf] * (size + 1)
        used = [False] * (size + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = math.inf
            j1 = 0
            for j in range(1, size + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(size + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    match_col_for_row = [-1] * n_rows
    for j in range(1, size + 1):
        if 1 <= p[j] <= n_rows and j <= n_cols:
            match_col_for_row[p[j] - 1] = j - 1
    return match_col_for_row


def plan_war(
    members: Sequence[WarMember],
    enemies: Sequence[WarEnemy],
    *,
    calibrate_with_simulator: bool = False,
    game_data: GameData | None = None,
) -> WarPlan:
    """Assign 2 attacks per member to maximize total expected Clan War stars."""
    if not members:
        raise ValueError("members must be a non-empty sequence of WarMember")
    if not enemies:
        raise ValueError("enemies must be a non-empty sequence of WarEnemy")
    if len({m.name for m in members}) != len(members):
        raise ValueError("members contains duplicate member names")
    if len({e.position for e in enemies}) != len(enemies):
        raise ValueError("enemies contains duplicate enemy positions")

    gd = load_game_data() if game_data is None else game_data
    ordered_enemies = tuple(sorted(enemies, key=lambda e: e.position))
    ordered_members = tuple(members)
    cal_offset = _calibrate_with_simulator(ordered_members, gd) if calibrate_with_simulator else 0.0

    prob_matrix: list[list[StarProbabilities]] = [
        [
            estimate_star_probabilities(m, e, calibration_offset=cal_offset, game_data=gd)
            for e in ordered_enemies
        ]
        for m in ordered_members
    ]

    # Wave 1: optimal bipartite matching prioritizing safe 3-star hits and TH snipes on high bases.
    wave1_weights: list[list[float]] = []
    for i in range(len(ordered_members)):
        row_w: list[float] = []
        for j in range(len(ordered_enemies)):
            pr = prob_matrix[i][j]
            bonus = 0.08 if pr.role == "triple" else (0.02 if pr.role == "th_snipe" else 0.0)
            row_w.append(pr.expected_stars + bonus)
        wave1_weights.append(row_w)

    wave1_match = _hungarian_max_weight(wave1_weights)
    base_cdf: dict[int, tuple[float, float, float, float]] = {
        e.position: (1.0, 1.0, 1.0, 1.0) for e in ordered_enemies
    }
    hit_bases_by_member: dict[str, set[int]] = {m.name: set() for m in ordered_members}
    assignments: list[AttackAssignment] = []

    for i, m in enumerate(ordered_members):
        j = wave1_match[i]
        if j < 0:
            continue
        e = ordered_enemies[j]
        pr = prob_matrix[i][j]
        prev_exp = _expected_from_cdf(base_cdf[e.position])
        new_cdf = _combine_cdf(base_cdf[e.position], pr.cdf())
        gain = _expected_from_cdf(new_cdf) - prev_exp
        base_cdf[e.position] = new_cdf
        hit_bases_by_member[m.name].add(e.position)
        assignments.append(
            AttackAssignment(
                member_name=m.name,
                attack_number=1,
                enemy_position=e.position,
                enemy_town_hall=e.town_hall,
                role=pr.role,
                star_probabilities=pr,
                expected_new_stars=round(gain, 4),
                reason=(
                    f"Welle 1 — {ROLE_DE[pr.role]}: TH{m.town_hall} -> #{e.position} "
                    f"TH{e.town_hall} (P3={pr.p3:.0%}, E={pr.expected_stars:.2f}*)"
                ),
            )
        )

    # Wave 2+: cleanup remaining open stars greedily by highest marginal expected star gain.
    remaining_slots: list[tuple[int, int]] = []
    for i, m in enumerate(ordered_members):
        used = len(hit_bases_by_member[m.name])
        for atk_num in range(used + 1, m.attacks + 1):
            remaining_slots.append((i, atk_num))

    while remaining_slots:
        best: tuple[float, int, str, int, int, int, tuple[float, float, float, float]] | None = None
        for slot_idx, (m_idx, _atk_num) in enumerate(remaining_slots):
            m = ordered_members[m_idx]
            for e_idx, e in enumerate(ordered_enemies):
                if len(ordered_enemies) >= 2 and e.position in hit_bases_by_member[m.name]:
                    continue
                pr = prob_matrix[m_idx][e_idx]
                prev_exp = _expected_from_cdf(base_cdf[e.position])
                new_cdf = _combine_cdf(base_cdf[e.position], pr.cdf())
                gain = _expected_from_cdf(new_cdf) - prev_exp
                cand = (-round(gain, 9), e.position, m.name, slot_idx, m_idx, e_idx, new_cdf)
                if best is None or cand < best:
                    best = cand
        if best is None:
            break
        neg_gain, _pos, _mname, slot_idx, m_idx, e_idx, new_cdf = best
        _, atk_num = remaining_slots.pop(slot_idx)
        m = ordered_members[m_idx]
        e = ordered_enemies[e_idx]
        pr = prob_matrix[m_idx][e_idx]
        prev_exp = _expected_from_cdf(base_cdf[e.position])
        gain = -neg_gain
        base_cdf[e.position] = new_cdf
        hit_bases_by_member[m.name].add(e.position)
        role: AttackRole = "cleanup" if prev_exp > 0.0 else pr.role
        assignments.append(
            AttackAssignment(
                member_name=m.name,
                attack_number=atk_num,
                enemy_position=e.position,
                enemy_town_hall=e.town_hall,
                role=role,
                star_probabilities=pr,
                expected_new_stars=round(gain, 4),
                reason=(
                    f"Welle {atk_num} — {ROLE_DE[role]}: TH{m.town_hall} -> #{e.position} "
                    f"TH{e.town_hall} (vorher {prev_exp:.2f}*, +{gain:.2f}* erwartet)"
                ),
            )
        )

    per_enemy = {pos: round(_expected_from_cdf(cdf), 4) for pos, cdf in sorted(base_cdf.items())}
    total_exp = round(sum(per_enemy.values()), 2)
    return WarPlan(
        members=ordered_members,
        enemies=ordered_enemies,
        assignments=tuple(assignments),
        expected_total_stars=total_exp,
        max_possible_stars=3 * len(ordered_enemies),
        per_enemy_expected_stars=per_enemy,
        calibrated_with_simulator=calibrate_with_simulator,
        calibration_offset=cal_offset,
    )
