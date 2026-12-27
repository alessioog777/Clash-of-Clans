"""Tests for cocplan.choose_army: TH12 realistic account, missing heroes, fallbacks, determinism."""

import pytest

from cocdata import load_game_data
from cocplan import ArmyChoice, choose_army


@pytest.fixture(scope="module")
def game_data():
    return load_game_data()


def _realistic_th12_unlocked() -> dict[str, int]:
    """Realistic TH12 account matching the prompt's hero levels."""
    return {
        # Heroes (exact prompt levels)
        "archer_queen": 49,
        "barbarian_king": 41,
        "minion_prince": 37,
        "grand_warden": 34,
        # Troops (TH12 realistic levels)
        "barbarian": 8,
        "archer": 8,
        "giant": 8,
        "goblin": 7,
        "wall_breaker": 7,
        "balloon": 8,
        "wizard": 8,
        "healer": 5,
        "dragon": 7,
        "pekka": 8,
        "baby_dragon": 6,
        "miner": 6,
        "electro_dragon": 3,
        "yeti": 2,
        "minion": 8,
        "hog_rider": 8,
        "valkyrie": 7,
        "golem": 8,
        "witch": 5,
        "lava_hound": 5,
        "bowler": 4,
        "ice_golem": 4,
        "headhunter": 2,
        # Spells
        "lightning_spell": 9,
        "healing_spell": 7,
        "rage_spell": 5,
        "jump_spell": 3,
        "freeze_spell": 7,
        "invisibility_spell": 4,
        "poison_spell": 6,
        "earthquake_spell": 5,
        "haste_spell": 5,
        # Sieges (TH12 Workshop L3)
        "wall_wrecker": 3,
        "battle_blimp": 3,
        "stone_slammer": 3,
        # Hero Equipment
        "earthquake_boots": 12,
        "spiky_ball": 15,
        "giant_gauntlet": 15,
        "rage_vial": 12,
        "vampstache": 10,
        "giant_arrow": 14,
        "healer_puppet": 14,
        "frozen_arrow": 12,
        "invisibility_vial": 12,
        "eternal_tome": 14,
        "rage_gem": 14,
        "healing_tome": 12,
        "life_gem": 12,
        "dark_orb": 12,
        "henchmen_puppet": 12,
        "metal_pants": 10,
    }


def _total_troop_space(comp: dict[str, int], gd) -> int:
    return sum(gd.troops[tid].housing_space * cnt for tid, cnt in comp.items())


def _total_spell_space(spells: dict[str, int], gd) -> int:
    return sum(gd.spells[sid].housing_space * cnt for sid, cnt in spells.items())


def test_th12_realistic_account_farm_and_war(game_data) -> None:
    unlocked = _realistic_th12_unlocked()
    heroes_avail = {
        "archer_queen": True,
        "barbarian_king": True,
        "minion_prince": True,
        "grand_warden": True,
    }

    farm = choose_army("farm", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    war = choose_army("war", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)

    assert isinstance(farm, ArmyChoice) and isinstance(war, ArmyChoice)
    assert not farm.is_fallback
    assert not war.is_fallback
    assert farm.army_id != war.army_id
    assert "sneaky" in farm.army_id or "super_barb" in farm.army_id or "baby_dragon" in farm.army_id
    assert _total_troop_space(farm.composition, game_data) <= 280
    assert _total_spell_space(farm.spells, game_data) <= 11
    assert _total_troop_space(war.composition, game_data) <= 280
    assert _total_spell_space(war.spells, game_data) <= 11
    assert war.siege in {"wall_wrecker", "battle_blimp", "stone_slammer"}
    assert len(war.heroes) <= 4
    for h, eqs in war.equipment.items():
        assert h in war.heroes
        assert len(eqs) <= 2
        for eq in eqs:
            assert unlocked[eq] >= 1
            assert game_data.hero_equipment[eq].hero_id == h
    assert len(farm.alternatives) >= 2
    assert len(war.alternatives) >= 2


def test_missing_hero_upgrading_still_yields_strong_army_and_substitutes(game_data) -> None:
    unlocked = _realistic_th12_unlocked()
    # Barbarian King is busy upgrading; Archer Queen, Grand Warden, Minion Prince are awake.
    heroes_avail = {
        "archer_queen": True,
        "barbarian_king": False,
        "minion_prince": True,
        "grand_warden": True,
    }
    choice = choose_army("war", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    assert "barbarian_king" not in choice.heroes
    assert "barbarian_king" not in choice.equipment
    assert set(choice.heroes) == {"archer_queen", "grand_warden", "minion_prince"}

    # Even with ALL heroes upgrading, farming still yields a valid army.
    all_down = {h: False for h in heroes_avail}
    farm_no_heroes = choose_army(
        "farm", 12, unlocked, 280, 11, False, all_down, game_data=game_data
    )
    assert farm_no_heroes.heroes == ()
    assert farm_no_heroes.siege is None
    assert _total_troop_space(farm_no_heroes.composition, game_data) <= 280


def test_underlevelled_key_troop_penalised_and_never_uses_locked_units(game_data) -> None:
    unlocked = _realistic_th12_unlocked()
    # Nerf goblins below Sneaky Goblin boost min (L7 -> L4): preset must be skipped.
    unlocked["goblin"] = 4
    heroes_avail = {"archer_queen": True, "barbarian_king": True, "grand_warden": True}
    farm = choose_army("farm", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    assert "sneaky_goblin" not in farm.composition
    assert any(a.army_id == "th12_farm_sneaky_goblins" and a.score < 0 for a in farm.alternatives)

    # Under-level Dragons to L1: Zap Dragons war army gets penalised below alternatives.
    war_unlocked = _realistic_th12_unlocked()
    war_unlocked["dragon"] = 1
    war = choose_army("war", 12, war_unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    assert war.army_id != "th12_war_zap_dragons"


def test_fallback_when_no_meta_army_fits_and_capacity_edge_cases(game_data) -> None:
    # Low TH (TH7 has no army_meta presets) with only basic troops unlocked.
    low_unlocked = {
        "barbarian": 4,
        "archer": 4,
        "dragon": 2,
        "lightning_spell": 4,
        "barbarian_king": 5,
        "barbarian_puppet": 6,
        "rage_vial": 6,
    }
    fb = choose_army(
        "war", 7, low_unlocked, 200, 6, False, {"barbarian_king": True}, game_data=game_data
    )
    assert fb.is_fallback is True
    assert "Fallback" in fb.reason
    assert fb.composition["dragon"] == 10
    assert _total_troop_space(fb.composition, game_data) == 200
    assert _total_spell_space(fb.spells, game_data) == 6
    assert fb.siege is None

    # Tight capacity edge cases: tiny camp (15), zero spell capacity, siege_available=False.
    tiny = choose_army(
        "farm", 7, low_unlocked, 15, 0, False, {"barbarian_king": False}, game_data=game_data
    )
    assert _total_troop_space(tiny.composition, game_data) <= 15
    assert tiny.spells == {}
    assert tiny.siege is None
    assert tiny.heroes == ()

    # Oversized camp (e.g. 300 at TH12) adapts without overflowing.
    th12_big = choose_army(
        "farm",
        12,
        _realistic_th12_unlocked(),
        260,
        9,
        False,
        {"archer_queen": True},
        game_data=game_data,
    )
    assert _total_troop_space(th12_big.composition, game_data) <= 260
    assert _total_spell_space(th12_big.spells, game_data) <= 9


def test_choose_army_determinism_and_boundary_validation(game_data) -> None:
    unlocked = _realistic_th12_unlocked()
    heroes_avail = {"archer_queen": True, "barbarian_king": True, "grand_warden": True}
    a = choose_army("war", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    b = choose_army("war", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)
    assert a == b

    with pytest.raises(ValueError, match="mode"):
        choose_army("invalid", 12, unlocked, 280, 11, True, heroes_avail, game_data=game_data)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="camp_capacity"):
        choose_army("war", 12, unlocked, 0, 11, True, heroes_avail, game_data=game_data)
    with pytest.raises(ValueError, match="spell_capacity"):
        choose_army("war", 12, unlocked, 280, -1, True, heroes_avail, game_data=game_data)
    with pytest.raises(ValueError, match="No unlocked troop"):
        choose_army("war", 12, {}, 280, 11, False, {}, game_data=game_data)
