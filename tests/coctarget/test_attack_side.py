"""Tests for coctarget.attack_side and `python -m coctarget attack-side` CLI."""

import json
import math
import random
from pathlib import Path

import pytest

from coctarget import (
    DEFAULT_SIDE_CONFIG,
    SIDES,
    EnemyBuilding,
    SideConfig,
    choose_attack_side,
)
from coctarget.__main__ import main as cli_main

EXAMPLE_JSON = Path(__file__).resolve().parent / "data" / "example_village.json"


def _rot90(b: EnemyBuilding) -> EnemyBuilding:
    """90-degree transform mapping nw->ne->se->sw->nw."""
    return EnemyBuilding(b.kind, 44.0 - b.ty, b.tx, b.confidence)


def _mirror_x(b: EnemyBuilding) -> EnemyBuilding:
    """Horizontal reflection swapping nw <-> se, keeping ne and sw."""
    return EnemyBuilding(b.kind, 44.0 - b.tx, b.ty, b.confidence)


def _mirror_y(b: EnemyBuilding) -> EnemyBuilding:
    """Vertical reflection swapping ne <-> sw, keeping nw and se."""
    return EnemyBuilding(b.kind, b.tx, 44.0 - b.ty, b.confidence)


def _mirror_diag(b: EnemyBuilding) -> EnemyBuilding:
    """Diagonal reflection (tx <-> ty) swapping nw <-> ne and sw <-> se."""
    return EnemyBuilding(b.kind, b.ty, b.tx, b.confidence)


@pytest.mark.parametrize(
    ("tx", "ty", "expected"),
    [
        (6.0, 22.0, "nw"),
        (38.0, 22.0, "se"),
        (22.0, 6.0, "ne"),
        (22.0, 38.0, "sw"),
    ],
)
def test_town_hall_near_each_side_selects_that_side(tx: float, ty: float, expected: str) -> None:
    dec = choose_attack_side([EnemyBuilding("town_hall", tx, ty)], DEFAULT_SIDE_CONFIG)
    assert dec.side == expected
    assert dec.order[0] == expected
    assert set(dec.order) == set(SIDES)
    assert dec.used_default is False
    assert dec.scores[expected] > max(v for k, v in dec.scores.items() if k != expected)


@pytest.mark.parametrize("army_type", ["air", "ground"])
@pytest.mark.parametrize("goal", ["stars", "loot"])
def test_symmetry_under_all_rotations_and_reflections(army_type: str, goal: str) -> None:
    # Asymmetric village with clear unique winner.
    base = [
        EnemyBuilding("town_hall", 10.0, 18.0, 0.95),
        EnemyBuilding("gold_storage", 8.0, 16.0, 0.90),
        EnemyBuilding("elixir_storage", 12.0, 20.0, 0.90),
        EnemyBuilding("dark_elixir_storage", 11.0, 15.0, 0.92),
        EnemyBuilding("air_defense", 30.0, 18.0, 0.90),
        EnemyBuilding("air_sweeper", 15.0, 32.0, 0.85),
        EnemyBuilding("inferno_tower", 22.0, 30.0, 0.88),
        EnemyBuilding("cannon", 28.0, 22.0, 0.80),
        EnemyBuilding("eagle_artillery", 32.0, 30.0, 0.95),
    ]
    cfg = SideConfig(army_type=army_type, goal=goal, min_margin=0.0)  # type: ignore[arg-type]
    base_dec = choose_attack_side(base, cfg)
    assert base_dec.side == "nw"

    rot_map = {"nw": "ne", "ne": "se", "se": "sw", "sw": "nw"}
    cur = list(base)
    expected = base_dec.side
    for _ in range(4):
        cur = [_rot90(b) for b in cur]
        expected = rot_map[expected]
        dec = choose_attack_side(cur, cfg)
        assert dec.side == expected

    # Reflections
    mx_map = {"nw": "se", "se": "nw", "ne": "ne", "sw": "sw"}
    my_map = {"ne": "sw", "sw": "ne", "nw": "nw", "se": "se"}
    md_map = {"nw": "ne", "ne": "nw", "sw": "se", "se": "sw"}
    assert choose_attack_side([_mirror_x(b) for b in base], cfg).side == mx_map[base_dec.side]
    assert choose_attack_side([_mirror_y(b) for b in base], cfg).side == my_map[base_dec.side]
    assert choose_attack_side([_mirror_diag(b) for b in base], cfg).side == md_map[base_dec.side]


def test_center_th_three_air_defenses_in_front_of_sw_air_vs_ground() -> None:
    th_only = [EnemyBuilding("town_hall", 22.0, 22.0)]
    with_ads = [
        *th_only,
        EnemyBuilding("air_defense", 22.0, 34.0),
        EnemyBuilding("air_defense", 18.0, 32.0),
        EnemyBuilding("air_defense", 26.0, 32.0),
    ]

    air_cfg = SideConfig(army_type="air", goal="stars")
    dec_air = choose_attack_side(with_ads, air_cfg)
    assert dec_air.side != "sw"
    assert dec_air.order[-1] == "sw"
    assert dec_air.used_default is False
    # Exact 3x air_defense penalty on sw.
    assert dec_air.scores["sw"] == pytest.approx(50.0 - 3 * air_cfg.air_defense_weight)

    # For ground armies, air_defense and air_sweeper change nothing at all.
    ground_cfg = SideConfig(army_type="ground", goal="stars")
    dec_g_base = choose_attack_side(th_only, ground_cfg)
    dec_g_ads = choose_attack_side(
        [*with_ads, EnemyBuilding("air_sweeper", 22.0, 30.0)], ground_cfg
    )
    assert dec_g_ads.scores == dec_g_base.scores
    assert dec_g_ads.side == dec_g_base.side == "sw"

    # Air defense counts strongest among all air-hitting defenses.
    for other in ("eagle_artillery", "inferno_tower", "air_sweeper", "x_bow", "wizard_tower"):
        assert air_cfg.air_defense_weight > air_cfg.defense_weight(other)

    # Inferno Tower and X-Bow penalize both air and ground.
    for kind in ("inferno_tower", "x_bow"):
        b = [*th_only, EnemyBuilding(kind, 22.0, 34.0)]
        assert choose_attack_side(b, air_cfg).scores["sw"] < 50.0
        assert choose_attack_side(b, ground_cfg).scores["sw"] < 50.0


def test_air_defense_outside_corridor_and_corridor_boundary() -> None:
    cfg = SideConfig(army_type="air", goal="stars", corridor_width=16.0)  # half_width = 8.0
    th = EnemyBuilding("town_hall", 22.0, 22.0)
    base_sw = choose_attack_side([th], cfg).scores["sw"]

    # Outside corridor laterally (|13.99 - 22.0| = 8.01 > 8.0): changes nothing on sw.
    out_lat = EnemyBuilding("air_defense", 13.99, 34.0)
    assert choose_attack_side([th, out_lat], cfg).scores["sw"] == base_sw

    # Exactly on corridor lateral boundary (|14.0 - 22.0| = 8.0 <= 8.0): counted!
    on_lat = EnemyBuilding("air_defense", 14.0, 34.0)
    assert choose_attack_side([th, on_lat], cfg).scores["sw"] == pytest.approx(
        base_sw - cfg.air_defense_weight
    )

    # Behind TH relative to sw (ty=21.99 -> depth=22.01 > 22.0): outside sw corridor.
    behind = EnemyBuilding("air_defense", 22.0, 21.99)
    assert choose_attack_side([th, behind], cfg).scores["sw"] == base_sw


def test_goal_loot_uses_storages_instead_of_town_hall() -> None:
    buildings = [
        EnemyBuilding("town_hall", 22.0, 38.0),  # near sw
        EnemyBuilding("gold_storage", 22.0, 6.0),  # near ne
        EnemyBuilding("elixir_storage", 20.0, 8.0),  # near ne
        EnemyBuilding("dark_elixir_storage", 24.0, 7.0),  # near ne
    ]
    assert choose_attack_side(buildings, SideConfig(goal="stars")).side == "sw"
    dec_loot = choose_attack_side(buildings, SideConfig(goal="loot"))
    assert dec_loot.side == "ne"
    assert dec_loot.used_default is False


def test_safety_min_confidence_exact_and_below_boundary() -> None:
    cfg = SideConfig(goal="stars", min_confidence=0.6)
    # Exactly 0.6 -> accepted, picks ne.
    dec_exact = choose_attack_side([EnemyBuilding("town_hall", 22.0, 6.0, 0.6)], cfg)
    assert dec_exact.side == "ne"
    assert dec_exact.used_default is False

    # Just below 0.6 -> ignored, falls back to default sw.
    dec_below = choose_attack_side([EnemyBuilding("town_hall", 22.0, 6.0, 0.5999)], cfg)
    assert dec_below.side == "sw"
    assert dec_below.used_default is True


def test_safety_missing_target_for_stars_and_loot_uses_default() -> None:
    # goal="stars" without confident TH (even with confident storages).
    dec_stars = choose_attack_side(
        [
            EnemyBuilding("gold_storage", 22.0, 6.0, 1.0),
            EnemyBuilding("town_hall", 22.0, 6.0, 0.59),
        ],
        SideConfig(goal="stars", min_confidence=0.6),
    )
    assert dec_stars.side == "sw"
    assert dec_stars.used_default is True

    # goal="loot" without confident storages (even with confident TH).
    dec_loot = choose_attack_side(
        [
            EnemyBuilding("town_hall", 22.0, 6.0, 1.0),
            EnemyBuilding("gold_storage", 22.0, 6.0, 0.59),
        ],
        SideConfig(goal="loot", min_confidence=0.6),
    )
    assert dec_loot.side == "sw"
    assert dec_loot.used_default is True


def test_safety_multiple_confident_town_halls_uses_default_with_clear_reason() -> None:
    # Two confident town halls -> vision error -> default side + clear reason.
    dec = choose_attack_side(
        [
            EnemyBuilding("town_hall", 22.0, 6.0, 0.9),
            EnemyBuilding("town_hall", 6.0, 22.0, 0.6),
        ],
        SideConfig(min_confidence=0.6),
    )
    assert dec.side == "sw"
    assert dec.used_default is True
    assert "multiple" in dec.reason.lower() and "town hall" in dec.reason.lower()

    # One confident TH + one low-confidence false positive -> valid!
    dec_ok = choose_attack_side(
        [
            EnemyBuilding("town_hall", 22.0, 6.0, 0.9),
            EnemyBuilding("town_hall", 6.0, 22.0, 0.59),
        ],
        SideConfig(min_confidence=0.6),
    )
    assert dec_ok.side == "ne"
    assert dec_ok.used_default is False


def test_safety_min_margin_exact_and_just_below_boundary() -> None:
    # TH at (22, ty): score(ne) = 100*(44-ty)/44, score(sw) = 100*ty/44.
    # Margin ne - sw = 100*(44 - 2*ty)/44.
    # For exact margin = 5.0 -> 44 - 2*ty = 2.2 -> ty = 20.9.
    cfg = SideConfig(goal="stars", min_margin=5.0, default_side="sw")

    dec_exact = choose_attack_side([EnemyBuilding("town_hall", 22.0, 20.9)], cfg)
    assert dec_exact.scores["ne"] - dec_exact.scores["sw"] == pytest.approx(5.0)
    assert dec_exact.side == "ne"
    assert dec_exact.used_default is False

    dec_below = choose_attack_side([EnemyBuilding("town_hall", 22.0, 20.91)], cfg)
    assert dec_below.scores["ne"] - dec_below.scores["sw"] < 5.0
    assert dec_below.side == "sw"
    assert dec_below.used_default is True
    assert dec_below.order[0] == "sw"


def test_safety_empty_list_and_deterministic_tie_breaking() -> None:
    dec_empty = choose_attack_side([])
    assert dec_empty.side == "sw"
    assert dec_empty.order == SIDES
    assert dec_empty.used_default is True

    # Perfectly symmetric village: tied scores resolve deterministically regardless of order.
    sym = [
        EnemyBuilding("town_hall", 22.0, 22.0),
        EnemyBuilding("air_defense", 22.0, 34.0),
        EnemyBuilding("air_defense", 22.0, 10.0),
        EnemyBuilding("air_defense", 10.0, 22.0),
        EnemyBuilding("air_defense", 34.0, 22.0),
    ]
    d1 = choose_attack_side(sym)
    d2 = choose_attack_side(list(reversed(sym)))
    assert d1 == d2
    assert d1.side == "sw"
    assert d1.used_default is True


def test_safety_boundary_validation_rejects_invalid_inputs() -> None:
    # Exact valid boundaries succeed.
    assert EnemyBuilding("town_hall", 0.0, 44.0, 0.0).tx == 0.0
    assert EnemyBuilding("town_hall", 44.0, 0.0, 1.0).confidence == 1.0

    # Unknown kind.
    with pytest.raises(ValueError, match="kind"):
        EnemyBuilding("mega_laser", 10.0, 10.0)

    # NaN, inf, -inf, bool, out-of-range coordinates.
    for bad in (math.nan, math.inf, -math.inf, True, False, -0.001, 44.001):
        with pytest.raises(ValueError, match="tx"):
            EnemyBuilding("town_hall", bad, 22.0)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="ty"):
            EnemyBuilding("town_hall", 22.0, bad)  # type: ignore[arg-type]

    # NaN, inf, bool, out-of-range confidence.
    for bad in (math.nan, math.inf, -math.inf, True, False, -0.001, 1.001):
        with pytest.raises(ValueError, match="confidence"):
            EnemyBuilding("town_hall", 22.0, 22.0, bad)  # type: ignore[arg-type]

    # Invalid SideConfig fields.
    with pytest.raises(ValueError, match="army_type"):
        SideConfig(army_type="sea")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="goal"):
        SideConfig(goal="trophies")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="default_side"):
        SideConfig(default_side="north")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="corridor_width"):
        SideConfig(corridor_width=0.0)
    with pytest.raises(ValueError, match="min_margin"):
        SideConfig(min_margin=-1.0)
    with pytest.raises(ValueError, match="min_confidence"):
        SideConfig(min_confidence=True)  # type: ignore[arg-type]


def test_randomized_2500_villages_no_crash_order_invariant() -> None:
    rng = random.Random(20261222)
    kinds = sorted(
        {
            "town_hall",
            "clan_castle",
            "eagle_artillery",
            "inferno_tower",
            "air_defense",
            "air_sweeper",
            "archer_tower",
            "wizard_tower",
            "x_bow",
            "gold_storage",
            "elixir_storage",
            "dark_elixir_storage",
            "cannon",
            "mortar",
        }
    )

    for _ in range(2500):
        n = rng.randint(0, 18)
        buildings = [
            EnemyBuilding(
                kind=rng.choice(kinds),
                tx=rng.uniform(0.0, 44.0),
                ty=rng.uniform(0.0, 44.0),
                confidence=rng.uniform(0.0, 1.0),
            )
            for _ in range(n)
        ]
        cfg = SideConfig(
            army_type=rng.choice(("air", "ground")),
            goal=rng.choice(("stars", "loot")),
            min_confidence=rng.uniform(0.3, 0.9),
            min_margin=rng.choice((0.0, 5.0, 10.0)),
            default_side=rng.choice(SIDES),
            corridor_width=rng.uniform(4.0, 24.0),
        )
        d1 = choose_attack_side(buildings, cfg)
        shuffled = list(buildings)
        rng.shuffle(shuffled)
        d2 = choose_attack_side(shuffled, cfg)

        assert d1 == d2
        assert d1.side in SIDES
        assert len(d1.order) == 4
        assert set(d1.order) == set(SIDES)
        assert d1.order[0] == d1.side
        assert set(d1.scores) == set(SIDES)
        assert all(math.isfinite(v) for v in d1.scores.values())
        assert isinstance(d1.reason, str) and d1.reason


def test_cli_attack_side_text_json_and_errors(capsys: pytest.CaptureFixture[str]) -> None:
    rc_txt = cli_main(["attack-side", str(EXAMPLE_JSON), "--army", "air", "--goal", "stars"])
    assert rc_txt == 0
    out_txt = capsys.readouterr().out
    assert "side: ne" in out_txt
    for s in SIDES:
        assert f"  {s}:" in out_txt
    assert "reason:" in out_txt

    rc_json = cli_main(
        ["attack-side", str(EXAMPLE_JSON), "--army", "ground", "--goal", "loot", "--json"]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["side"] in SIDES
    assert set(payload["order"]) == set(SIDES)
    assert set(payload["scores"]) == set(SIDES)
    assert payload["army_type"] == "ground"
    assert payload["goal"] == "loot"
    assert isinstance(payload["reason"], str) and payload["reason"]

    rc_err = cli_main(["attack-side", "nonexistent_village_file.json"])
    assert rc_err == 2
    assert "error:" in capsys.readouterr().err


def test_corridor_boundary_tolerance_and_one_decimal_symmetry() -> None:
    # Exact reproduction: |8.1 - 16.1| == 8.000000000000002 in IEEE 754 float,
    # whereas mirrored |35.9 - 27.9| == 8.0. Both must count the air_defense!
    cfg = SideConfig(army_type="air", goal="stars", min_margin=0.0)
    orig = [
        EnemyBuilding("town_hall", 16.1, 30.0),
        EnemyBuilding("air_defense", 8.1, 40.0),
    ]
    mirrored = [_mirror_x(b) for b in orig]
    dec_orig = choose_attack_side(orig, cfg)
    dec_mir = choose_attack_side(mirrored, cfg)
    assert dec_orig.scores["sw"] == dec_mir.scores["sw"]
    assert dec_orig.scores["sw"] == pytest.approx(100.0 * (30.0 / 44.0) - cfg.air_defense_weight)

    # Also verify depth boundary tolerance with 1-decimal coords (e.g. 44.0 - 16.1 vs 16.1).
    depth_orig = [
        EnemyBuilding("town_hall", 22.0, 16.1),
        EnemyBuilding("air_defense", 22.0, 16.1),
    ]
    depth_mir = [_mirror_y(b) for b in depth_orig]
    assert (
        choose_attack_side(depth_orig, cfg).scores["ne"]
        == (choose_attack_side(depth_mir, cfg).scores["sw"])
    )

    # Symmetry across many 1-decimal-place villages (including exact 8.0 corridor edges).
    rng = random.Random(20261226)
    mx_map = {"nw": "se", "se": "nw", "ne": "ne", "sw": "sw"}
    my_map = {"ne": "sw", "sw": "ne", "nw": "nw", "se": "se"}
    rot_map = {"nw": "ne", "ne": "se", "se": "sw", "sw": "nw"}
    for _ in range(150):
        th_x = round(rng.randint(80, 360) / 10.0, 1)
        th_y = round(rng.randint(80, 360) / 10.0, 1)
        village = [
            EnemyBuilding("town_hall", th_x, th_y),
            EnemyBuilding(
                "air_defense", round(max(0.0, th_x - 8.0), 1), min(44.0, round(th_y + 5.0, 1))
            ),
            EnemyBuilding(
                "air_defense", round(min(44.0, th_x + 8.0), 1), max(0.0, round(th_y - 5.0, 1))
            ),
            EnemyBuilding(
                "gold_storage",
                round(rng.randint(10, 430) / 10.0, 1),
                round(rng.randint(10, 430) / 10.0, 1),
            ),
            EnemyBuilding(
                "cannon",
                round(rng.randint(10, 430) / 10.0, 1),
                round(rng.randint(10, 430) / 10.0, 1),
            ),
        ]
        for goal in ("stars", "loot"):
            c = SideConfig(army_type="air", goal=goal, min_margin=0.0)  # type: ignore[arg-type]
            base = choose_attack_side(village, c)
            mx = choose_attack_side([_mirror_x(b) for b in village], c)
            my = choose_attack_side([_mirror_y(b) for b in village], c)
            r90 = choose_attack_side([_rot90(b) for b in village], c)
            for s in SIDES:
                assert base.scores[s] == mx.scores[mx_map[s]]
                assert base.scores[s] == my.scores[my_map[s]]
                assert base.scores[s] == r90.scores[rot_map[s]]


def test_huge_integer_raises_value_error_and_cli_handles_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    huge = 10**400
    with pytest.raises(ValueError, match="tx"):
        EnemyBuilding("town_hall", huge, 22.0)
    with pytest.raises(ValueError, match="min_margin"):
        SideConfig(min_margin=huge)

    bad_json = tmp_path / "huge.json"
    bad_json.write_text(f'[{{"kind": "town_hall", "tx": {huge}, "ty": 22}}]', encoding="utf-8")
    rc = cli_main(["attack-side", str(bad_json)])
    assert rc == 2
    assert "error:" in capsys.readouterr().err


def test_goal_loot_ignores_zero_weight_storages_and_falls_back_to_default() -> None:
    # Only a gold_storage exists, but gold_storage_weight == 0 -> no valid loot target -> default!
    # Put air_defense on sw so without the fix sw would be penalized and ne would be chosen.
    cfg_zero_gold = SideConfig(goal="loot", gold_storage_weight=0.0, default_side="sw")
    dec_none = choose_attack_side(
        [
            EnemyBuilding("gold_storage", 22.0, 22.0),
            EnemyBuilding("air_defense", 22.0, 36.0),
        ],
        cfg_zero_gold,
    )
    assert dec_none.side == "sw"
    assert dec_none.used_default is True

    # Gold storage (weight 0) near ne with air_defense in front must NOT penalize ne or count
    # as a target; elixir_storage (weight 1) near ne is the sole target!
    dec_mixed = choose_attack_side(
        [
            EnemyBuilding("gold_storage", 6.0, 6.0),
            EnemyBuilding("air_defense", 6.0, 2.0),  # in ne corridor of gold_storage, NOT elixir
            EnemyBuilding("elixir_storage", 30.0, 6.0),
        ],
        SideConfig(army_type="air", goal="loot", gold_storage_weight=0.0, min_margin=0.0),
    )
    assert dec_mixed.side == "ne"
    assert dec_mixed.used_default is False
    assert dec_mixed.scores["ne"] == pytest.approx(100.0 * (38.0 / 44.0))
