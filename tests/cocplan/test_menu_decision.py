"""Unit and scenario tests for the live builder-menu upgrade decision engine."""

import pytest

from cocdata import load_game_data
from cocplan import (
    MenuDecisionConfig,
    MenuRow,
    MenuSnapshot,
    NoDecision,
    UpgradeDecision,
    decide_menu_upgrade,
    normalize_german_name,
    resolve_menu_name,
)


@pytest.fixture(scope="module")
def game_data():
    return load_game_data()


def _live_snapshot_2026_12_17(
    *,
    complete: bool = True,
    free_builders: int = 5,
    event_discount: float | None = 0.5,
) -> MenuSnapshot:
    """Exact live builder-menu snapshot from 17.12.2026 (TH12, 50% event prices)."""
    rows = [
        MenuRow("Bogenschützen-Königin", "hero", 1, 49, 41_000, "dark_elixir"),
        MenuRow("Squad-Kaserne", "new_building", 1, None, 850_000, "elixir"),
        MenuRow("Fertigungsstation", "new_building", 1, None, None, "free"),
        MenuRow("Barbarenkönig", "hero", 1, 41, 29_000, "dark_elixir"),
        MenuRow("Lakaienprinz", "hero", 1, 37, 21_000, "dark_elixir"),
        MenuRow("Großer Wächter", "hero", 1, 34, 3_700_000, "elixir"),
        MenuRow("Bogenschützenturm", "building", 7, 15, 650_000, "gold"),
        MenuRow("Kanone", "building", 6, 15, 600_000, "gold"),
        MenuRow("Sprungfalle", "trap", 8, None, 500_000, "gold"),
        MenuRow("Riesenbombe", "trap", 6, None, 375_000, "gold"),
        MenuRow("Luftbombe", "trap", 6, None, 275_000, "gold"),
        MenuRow("Bombe", "trap", 6, None, 250_000, "gold"),
        MenuRow("Mauer", "wall", 3, 13, 750_000, "gold"),
        MenuRow("Mauer", "wall", 10, 12, 500_000, "gold"),
        MenuRow("Mauer", "wall", 278, 11, 250_000, "gold"),
        MenuRow("Mauer", "wall", 2, 10, 100_000, "gold"),
        MenuRow("Rathaus", "town_hall", 1, 13, 4_500_000, "gold"),
    ]
    return MenuSnapshot(
        rows=rows,
        complete=complete,
        resources={"gold": 13_500_000, "elixir": 13_500_000, "dark_elixir": 240_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=free_builders,
        total_builders=5,
        town_hall_level=12,
        event_discount=event_discount,
    )


def test_live_snapshot_2026_12_17_chooses_new_building_and_ranks_deterministically(game_data):
    snapshot = _live_snapshot_2026_12_17()
    result = decide_menu_upgrade(snapshot, game_data=game_data)

    assert isinstance(result.decision, UpgradeDecision)
    assert result.decision.row.kind == "new_building"
    assert result.decision.cocdata_id == "squad_barracks"
    assert result.decision.from_level == 0
    assert result.decision.to_level == 1
    assert result.decision.price == 850_000
    assert result.decision.resource == "elixir"

    ranked_ids = [(d.cocdata_id, d.from_level, d.to_level, d.priority_tier) for d in result.ranked]
    assert ranked_ids == [
        ("squad_barracks", 0, 1, "new_building"),
        ("crafting_station", 0, 1, "new_building"),
        ("grand_warden", 33, 34, "heroes"),
        ("minion_prince", 36, 37, "heroes"),
        ("barbarian_king", 40, 41, "heroes"),
        ("archer_queen", 48, 49, "heroes"),
        ("cannon", 14, 15, "other_defenses"),
        ("archer_tower", 14, 15, "other_defenses"),
        ("bomb", 7, 8, "traps"),
        ("air_bomb", 4, 5, "traps"),
        ("giant_bomb", 3, 4, "traps"),
        ("spring_trap", 5, 6, "traps"),
    ]
    assert all(d.cocdata_id not in ("wall", "town_hall") for d in result.ranked)

    skipped_summary = [(s.cocdata_id, s.row.target_level, s.skip_code) for s in result.skipped]
    assert skipped_summary == [
        ("wall", 13, "wall_excluded"),
        ("wall", 12, "wall_excluded"),
        ("wall", 11, "wall_excluded"),
        ("wall", 10, "wall_excluded"),
        ("town_hall", 13, "town_hall_disabled"),
    ]
    assert result.wall_budget == {"gold": 13_500_000, "elixir": 12_650_000}

    # Determinism check.
    assert decide_menu_upgrade(snapshot, game_data=game_data) == result


def test_name_mapping_exact_normalised_and_no_fuzzy_guessing(game_data):
    exact = resolve_menu_name("Bogenschützen-Königin", game_data)
    assert exact is not None
    assert exact.cocdata_id == "archer_queen"
    assert exact.entity_kind == "hero"
    assert exact.match_mode == "exact"

    # Casefold + ß/ss + hyphen/space normalisation.
    norm_warden = resolve_menu_name("  GROSSER  WÄCHTER ", game_data)
    assert norm_warden is not None
    assert norm_warden.cocdata_id == "grand_warden"
    assert norm_warden.match_mode == "normalized"

    norm_queen = resolve_menu_name("bogenschützen königin", game_data)
    assert norm_queen is not None
    assert norm_queen.cocdata_id == "archer_queen"
    assert norm_queen.match_mode == "normalized"

    assert normalize_german_name("Großer-Wächter") == "grosser wächter"

    # No fuzzy guessing: typos or missing separators are rejected.
    assert resolve_menu_name("Bogenschützenkönigin", game_data) is None
    assert resolve_menu_name("Kanonee", game_data) is None
    assert resolve_menu_name("Bogenschützentur", game_data) is None
    assert resolve_menu_name("", game_data) is None


def test_price_mismatch_rejected(game_data):
    snapshot = MenuSnapshot(
        rows=[
            MenuRow("Bogenschützenturm", "building", 7, 15, 6_500_000, "gold"),
            MenuRow("Sprungfalle", "trap", 8, None, 999_999, "gold"),
            MenuRow("Kanone", "building", 6, 15, 600_000, "elixir"),
            MenuRow("Squad-Kaserne", "new_building", 1, None, None, "free"),
        ],
        complete=True,
        resources={"gold": 10_000_000, "elixir": 10_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=4,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.5,
    )
    result = decide_menu_upgrade(snapshot, game_data=game_data)

    assert isinstance(result.decision, NoDecision)
    assert result.ranked == ()
    assert [(s.cocdata_id, s.skip_code) for s in result.skipped] == [
        ("archer_tower", "price_mismatch"),
        ("spring_trap", "price_mismatch"),
        ("cannon", "price_mismatch"),
        ("squad_barracks", "price_mismatch"),
    ]


def test_incomplete_snapshot_never_chooses_town_hall(game_data):
    snapshot = MenuSnapshot(
        rows=[
            MenuRow("Mauer", "wall", 10, 13, 750_000, "gold"),
            MenuRow("Rathaus", "town_hall", 1, 13, 4_500_000, "gold"),
        ],
        complete=False,
        resources={"gold": 10_000_000, "elixir": 10_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.5,
    )
    cfg = MenuDecisionConfig(allow_town_hall_upgrade=True, town_hall_max_price=10_000_000)
    result = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg)

    assert isinstance(result.decision, NoDecision)
    assert [s.skip_code for s in result.skipped] == [
        "wall_excluded",
        "town_hall_incomplete_snapshot",
    ]


def test_town_hall_only_walls_and_deco_left_switch_and_ceiling(game_data):
    snapshot = MenuSnapshot(
        rows=[
            MenuRow("Helferhütte", "building", 1, 1, 500, "gems"),
            MenuRow("Mauer", "wall", 100, 13, 750_000, "gold"),
            MenuRow("Rathaus", "town_hall", 1, 13, 4_500_000, "gold"),
        ],
        complete=True,
        resources={"gold": 10_000_000, "elixir": 5_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=3,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.5,
    )

    # Switch ON + price <= ceiling -> Town Hall chosen.
    cfg_ok = MenuDecisionConfig(allow_town_hall_upgrade=True, town_hall_max_price=5_000_000)
    res_ok = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg_ok)
    assert isinstance(res_ok.decision, UpgradeDecision)
    assert res_ok.decision.cocdata_id == "town_hall"
    assert res_ok.decision.from_level == 12
    assert res_ok.decision.to_level == 13
    assert res_ok.decision.price == 4_500_000
    assert res_ok.wall_budget == {"gold": 5_500_000, "elixir": 5_000_000}

    # Switch OFF -> NoDecision.
    cfg_off = MenuDecisionConfig(allow_town_hall_upgrade=False, town_hall_max_price=5_000_000)
    res_off = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg_off)
    assert isinstance(res_off.decision, NoDecision)
    assert res_off.skipped[-1].skip_code == "town_hall_disabled"

    # Price above ceiling -> NoDecision.
    cfg_cap = MenuDecisionConfig(allow_town_hall_upgrade=True, town_hall_max_price=4_000_000)
    res_cap = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg_cap)
    assert isinstance(res_cap.decision, NoDecision)
    assert res_cap.skipped[-1].skip_code == "town_hall_above_price_ceiling"

    # Ceiling unset -> NoDecision.
    cfg_none = MenuDecisionConfig(allow_town_hall_upgrade=True, town_hall_max_price=None)
    res_none = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg_none)
    assert isinstance(res_none.decision, NoDecision)
    assert res_none.skipped[-1].skip_code == "town_hall_no_price_ceiling"


def test_town_hall_blocked_by_remaining_trap_or_ambiguous_row(game_data):
    cfg = MenuDecisionConfig(allow_town_hall_upgrade=True, town_hall_max_price=10_000_000)

    # A remaining unaffordable trap still blocks Town Hall.
    snap_trap = MenuSnapshot(
        rows=[
            MenuRow("Bombe", "trap", 1, None, 500_000, "gold"),
            MenuRow("Rathaus", "town_hall", 1, 13, 9_000_000, "gold"),
        ],
        complete=True,
        resources={"gold": 9_000_000, "elixir": 0, "dark_elixir": 0},
        storage_caps={"gold": 14_000_000},
        free_builders=1,
        total_builders=5,
        town_hall_level=12,
    )
    res_trap = decide_menu_upgrade(snap_trap, game_data=game_data, config=cfg)
    assert isinstance(res_trap.decision, UpgradeDecision)
    assert res_trap.decision.cocdata_id == "bomb"
    assert res_trap.skipped[0].skip_code == "town_hall_blocked_by_upgrades"

    # Duplicate Town Hall row is ambiguous and rejected.
    snap_dup = MenuSnapshot(
        rows=[
            MenuRow("Rathaus", "town_hall", 1, 13, 9_000_000, "gold"),
            MenuRow("Rathaus", "town_hall", 1, 13, 9_000_000, "gold"),
        ],
        complete=True,
        resources={"gold": 10_000_000},
        storage_caps={"gold": 14_000_000},
        free_builders=1,
        total_builders=5,
        town_hall_level=12,
    )
    res_dup = decide_menu_upgrade(snap_dup, game_data=game_data, config=cfg)
    assert isinstance(res_dup.decision, NoDecision)
    assert [s.skip_code for s in res_dup.skipped] == ["town_hall_ambiguous", "town_hall_ambiguous"]


def test_gems_unknown_busy_locked_and_zero_builders_never_chosen(game_data):
    rows = [
        MenuRow("Bauhütte", "building", 1, 1, 250, "gems"),
        MenuRow("Fantasieturm", "building", 1, 2, 100_000, "gold"),
        MenuRow("Kanone", "building", 1, 15, 1_200_000, "gold", busy=True),
        MenuRow("Bogenschützenturm", "building", 1, 15, 1_300_000, "gold", locked=True),
        MenuRow("Minenwerfer", "building", 1, 12, 1_000_000, "unknown"),
    ]
    snap = MenuSnapshot(
        rows=rows,
        complete=True,
        resources={"gold": 10_000_000, "elixir": 10_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
    )
    res = decide_menu_upgrade(snap, game_data=game_data)
    assert isinstance(res.decision, NoDecision)
    assert [s.skip_code for s in res.skipped] == [
        "gems_forbidden",
        "unknown_name",
        "busy",
        "locked",
        "unknown_resource",
    ]

    # Zero free builders returns NoDecision even when valid upgrades exist.
    snap_zero = _live_snapshot_2026_12_17(free_builders=0)
    res_zero = decide_menu_upgrade(snap_zero, game_data=game_data)
    assert isinstance(res_zero.decision, NoDecision)
    assert res_zero.ranked == ()
    assert any(s.skip_code == "no_free_builders" for s in res_zero.skipped)


def test_keep_one_hero_for_attacks_policy(game_data):
    # At TH12 (4 unlocked heroes), 3 heroes busy -> last idle hero is skipped when policy is on.
    rows = [
        MenuRow("Barbarenkönig", "hero", 1, 41, 58_000, "dark_elixir", busy=True),
        MenuRow("Lakaienprinz", "hero", 1, 37, 42_000, "dark_elixir", busy=True),
        MenuRow("Großer Wächter", "hero", 1, 34, 7_400_000, "elixir", busy=True),
        MenuRow("Bogenschützen-Königin", "hero", 1, 49, 82_000, "dark_elixir", busy=False),
        MenuRow("Kanone", "building", 1, 15, 1_200_000, "gold"),
    ]
    snap = MenuSnapshot(
        rows=rows,
        complete=True,
        resources={"gold": 5_000_000, "elixir": 5_000_000, "dark_elixir": 200_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
    )
    res_keep = decide_menu_upgrade(
        snap, game_data=game_data, config=MenuDecisionConfig(keep_one_hero_for_attacks=True)
    )
    assert isinstance(res_keep.decision, UpgradeDecision)
    assert res_keep.decision.cocdata_id == "cannon"
    assert any(
        s.cocdata_id == "archer_queen" and s.skip_code == "keep_one_hero_for_attacks"
        for s in res_keep.skipped
    )

    res_all = decide_menu_upgrade(
        snap, game_data=game_data, config=MenuDecisionConfig(keep_one_hero_for_attacks=False)
    )
    assert isinstance(res_all.decision, UpgradeDecision)
    assert res_all.decision.cocdata_id == "archer_queen"


def test_storage_bottleneck_and_reserve_and_fullest_storage_tiebreak(game_data):
    # Elixir cap below Clan Castle L8 cost (5M elixir) promotes Elixir Storage above Workshop.
    cc_lvl = game_data.buildings["clan_castle"].get_level(8)
    es_lvl = game_data.buildings["elixir_storage"].get_level(13)
    wk_lvl = game_data.buildings["workshop"].get_level(3)

    snap = MenuSnapshot(
        rows=[
            MenuRow("Clanburg", "building", 1, 8, cc_lvl.cost, cc_lvl.resource),
            MenuRow("Elixierlager", "building", 1, 13, es_lvl.cost, es_lvl.resource),
            MenuRow("Werkstatt", "building", 1, 3, wk_lvl.cost, wk_lvl.resource),
        ],
        complete=True,
        resources={"gold": 4_000_000, "elixir": 4_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000, "elixir": cc_lvl.cost - 1},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
    )
    res = decide_menu_upgrade(snap, game_data=game_data)
    assert isinstance(res.decision, UpgradeDecision)
    assert res.decision.cocdata_id == "elixir_storage"
    assert res.decision.priority_tier == "storage_bottleneck"
    assert [d.cocdata_id for d in res.ranked] == ["elixir_storage", "workshop"]
    assert any(
        s.cocdata_id == "clan_castle" and s.skip_code == "insufficient_resources"
        for s in res.skipped
    )

    # Reserve enforcement skips upgrades leaving less than configured reserve.
    cfg_res = MenuDecisionConfig(
        resource_reserves=(("gold", 3_500_000), ("elixir", 3_500_000), ("dark_elixir", 0))
    )
    res_reserved = decide_menu_upgrade(snap, game_data=game_data, config=cfg_res)
    assert isinstance(res_reserved.decision, NoDecision)
    assert any(s.skip_code == "below_reserve" for s in res_reserved.skipped)
    assert res_reserved.wall_budget == {"gold": 500_000, "elixir": 500_000}


def test_within_tier_prefers_fullest_storage_then_cheaper(game_data):
    # Both Grand Warden (elixir) and Archer Queen (dark_elixir) are in 'heroes'.
    # Dark Elixir storage at 95% full beats Elixir storage at 60% full.
    snap = MenuSnapshot(
        rows=[
            MenuRow("Großer Wächter", "hero", 1, 34, 7_400_000, "elixir"),
            MenuRow("Bogenschützen-Königin", "hero", 1, 49, 82_000, "dark_elixir"),
        ],
        complete=True,
        resources={"gold": 1_000_000, "elixir": 8_400_000, "dark_elixir": 285_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
    )
    res = decide_menu_upgrade(snap, game_data=game_data)
    assert isinstance(res.decision, UpgradeDecision)
    assert res.decision.cocdata_id == "archer_queen"
    assert [d.cocdata_id for d in res.ranked] == ["archer_queen", "grand_warden"]


def test_input_boundary_validation_errors():
    with pytest.raises(ValueError, match="MenuRow.kind"):
        MenuRow("Kanone", "invalid", 1, 1, 100, "gold")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="MenuRow.count"):
        MenuRow("Kanone", "building", 0, 1, 100, "gold")
    with pytest.raises(ValueError, match="MenuRow.price"):
        MenuRow("Kanone", "building", 1, 1, -1, "gold")
    with pytest.raises(ValueError, match="MenuSnapshot.free_builders"):
        MenuSnapshot((), True, {}, {}, free_builders=6, total_builders=5, town_hall_level=12)
    with pytest.raises(ValueError, match="MenuSnapshot.event_discount"):
        MenuSnapshot((), True, {}, {}, 1, 5, 12, event_discount=1.5)
    with pytest.raises(ValueError, match="MenuDecisionConfig.town_hall_max_price"):
        MenuDecisionConfig(town_hall_max_price=-10)
