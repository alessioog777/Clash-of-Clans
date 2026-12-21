"""Tests for cocplan.rewards.choose_reward."""

import pytest

from cocplan.rewards import choose_reward, normalize_card


def test_farm_mode_picks_emptiest_resource_storage():
    cards = ["gold", "elixir", "dark_elixir"]
    assert choose_reward(cards, "farm", {"gold": 0.8, "elixir": 0.2, "dark_elixir": 0.5}) == 1
    assert choose_reward(cards, "farm", {"gold": 0.1, "elixir": 0.2, "dark_elixir": 0.5}) == 0
    assert choose_reward(cards, "farm", {"gold": 0.9, "elixir": 0.9, "dark_elixir": 0.05}) == 2
    # Equal fill breaks deterministically by first card index
    assert choose_reward(cards, "farm", {"gold": 0.5, "elixir": 0.5, "dark_elixir": 0.5}) == 0
    # Resource beats boosts and gems in farm mode
    assert choose_reward(["troop_boost", "builder_boost", "gold"], "farm", {"gold": 0.9}) == 2


def test_farm_mode_boost_priority_when_no_resource():
    # builder_boost > research_boost > resource_potion > power_potion
    assert choose_reward(["power_potion", "research_boost", "builder_boost"], "farm", {}) == 2
    assert choose_reward(["power_potion", "resource_potion", "research_boost"], "farm", {}) == 2
    assert choose_reward(["gems", "power_potion", "resource_potion"], "farm", {}) == 2
    assert choose_reward(["gems", "troop_boost", "power_potion"], "farm", {}) == 2
    # Short aliases also supported
    assert choose_reward(["research", "builder", "gems"], "farm", {}) == 1


def test_war_mode_combat_boost_priority_and_farm_fallback():
    # troop_boost > spell_boost > hero_boost > power_potion
    assert choose_reward(["gold", "spell_boost", "troop_boost"], "war", {"gold": 0.0}) == 2
    assert choose_reward(["hero_boost", "spell_boost", "power_potion"], "war", {}) == 1
    assert choose_reward(["power_potion", "hero_boost", "gold"], "war", {"gold": 0.0}) == 1
    assert choose_reward(["gold", "builder_boost", "power_potion"], "war", {"gold": 0.0}) == 2

    # Without war boosts, falls back to farm logic (emptiest resource, then farm boosts)
    assert (
        choose_reward(["gold", "elixir", "builder_boost"], "war", {"gold": 0.7, "elixir": 0.1}) == 1
    )
    assert choose_reward(["gems", "research_boost", "builder_boost"], "war", {}) == 2


def test_gems_and_unknown_cards_only_as_last_resort():
    assert choose_reward(["unknown_a", "gems", "builder_boost"], "farm", {}) == 2
    assert choose_reward(["unknown_a", "gems", "unknown_b"], "farm", {}) == 1
    assert choose_reward(["unknown_a", "gems", "unknown_b"], "war", {}) == 1
    # Only unknown cards -> deterministic index 0
    assert choose_reward(["mystery_card_1", "mystery_card_2", "mystery_card_3"], "farm", {}) == 0
    assert choose_reward(["mystery_card_1", "mystery_card_2", "mystery_card_3"], "war", {}) == 0


def test_choose_reward_input_validation():
    with pytest.raises(ValueError, match="cards"):
        choose_reward([], "farm", {})
    with pytest.raises(ValueError, match="mode"):
        choose_reward(["gold"], "invalid", {})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="fill"):
        choose_reward(["gold"], "farm", {"gold": 1.5})
    with pytest.raises(ValueError, match="fill"):
        choose_reward(["gold"], "farm", {"gold": -0.1})


def test_normalize_card_maps_english_titles_and_marks_unknowns():
    assert normalize_card("Gold") == "gold"
    assert normalize_card("  Elixir  ") == "elixir"
    assert normalize_card("Dark Elixir") == "dark_elixir"
    assert normalize_card("Builder Potion") == "builder_boost"
    assert normalize_card("Research Potion") == "research_boost"
    assert normalize_card("Resource Potion") == "resource_potion"
    assert normalize_card("Power Potion") == "power_potion"
    assert normalize_card("Troop Boost") == "troop_boost"
    assert normalize_card("Spell Boost") == "spell_boost"
    assert normalize_card("Hero Potion") == "hero_boost"
    assert normalize_card("Gems") == "gems"
    assert normalize_card("Clock Tower Potion") == "unknown:Clock Tower Potion"

    # choose_reward also works directly on English in-game titles
    assert (
        choose_reward(
            ["Builder Potion", "Dark Elixir", "Gold"],
            "farm",
            {"gold": 0.9, "dark_elixir": 0.1},
        )
        == 1
    )
    assert choose_reward(["Gold", "Clock Tower Potion", "Troop Boost"], "war", {"gold": 0.0}) == 2
    with pytest.raises(ValueError, match="text"):
        normalize_card("   ")
