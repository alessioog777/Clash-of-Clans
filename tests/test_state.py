import pytest

from cocbot.state import GameState, Screen


def test_screen_values_are_the_lower_case_names():
    assert [screen.value for screen in Screen] == [
        "unknown",
        "loading",
        "village",
        "attack_search",
        "battle",
        "battle_result",
        "disconnected",
    ]
    assert all(screen.value == screen.name.lower() for screen in Screen)
    assert Screen("village") is Screen.VILLAGE


def test_defaults():
    state = GameState()
    assert state.screen is Screen.UNKNOWN
    assert state.screen_score == 0.0
    assert state.town_hall_level is None
    assert state.observed_at is None


def test_update_screen():
    state = GameState()
    state.update_screen(Screen.VILLAGE, 0.93, now=1234.5)
    assert state.screen is Screen.VILLAGE
    assert state.screen_score == 0.93
    assert state.observed_at == 1234.5
    # Stage 1 never fills the town hall level.
    assert state.town_hall_level is None


def test_update_screen_accepts_the_string_value_and_rejects_unknown_names():
    state = GameState()
    state.update_screen("battle", 1, now=2)
    assert state.screen is Screen.BATTLE
    with pytest.raises(ValueError):
        state.update_screen("castle", 1.0, now=3)


def test_town_hall_level_can_be_set_by_a_later_stage():
    state = GameState(town_hall_level=11)
    assert state.town_hall_level == 11
