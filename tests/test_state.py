import pytest

from cocbot.state import GameState, Screen


def test_screen_values_are_the_lower_case_names():
    assert [screen.value for screen in Screen] == [
        "unknown",
        "loading",
        "village",
        "attack_menu",
        "army_window",
        "army_editor",
        "attack_search",
        "scout",
        "battle",
        "battle_active",
        "reward_popup",
        "battle_result",
        "notification_popup",
        "welcome_back",
        "attacked",
        "star_bonus",
        "bonus_chest",
        "chest_reward",
        "card_pack",
        "season_bank",
        "event_talk",
        "disconnected",
        "rate_dialog",
        "connection_lost",
        "popup",
        "system_dialog",
        "upgrade_dialog",
        "builder_menu",
        "placement",
        "th_blocked",
        "night_village",
        "night_menu",
        "night_upgrade_dialog",
        "night_troop_dialog",
        "night_upgrade_units",
        "night_cart",
        "night_boost_dialog",
        "night_start_attack",
        "night_army",
        "night_search",
        "night_scout",
        "night_battle",
        "night_result",
        "night_star_bonus",
    ]
    assert all(screen.value == screen.name.lower() for screen in Screen)
    assert Screen("village") is Screen.VILLAGE


def test_defaults():
    state = GameState()
    assert state.screen is Screen.UNKNOWN
    assert state.screen_score == 0.0
    assert state.town_hall_level is None
    assert state.observed_at is None
    assert state.screen_since is None
    assert state.foreground is None
    assert state.total_game_restarts == 0
    assert state.total_emulator_restarts == 0
    assert state.consecutive_game_restarts == 0
    assert state.consecutive_emulator_restarts == 0
    assert state.last_recovery_at is None
    assert state.screen_age(now=50.0) == 0.0


def test_update_screen():
    state = GameState()
    state.update_screen(Screen.VILLAGE, 0.93, now=1234.5)
    assert state.screen is Screen.VILLAGE
    assert state.screen_score == 0.93
    assert state.observed_at == 1234.5
    # Stage 1 never fills the town hall level.
    assert state.town_hall_level is None


def test_screen_since_only_moves_when_the_screen_changes():
    state = GameState()
    state.update_screen(Screen.UNKNOWN, 0.0, now=10.0)
    # The very first classification sets it, even though the default screen is unknown too.
    assert state.screen_since == 10.0
    state.update_screen(Screen.UNKNOWN, 0.2, now=14.0)
    assert state.screen_since == 10.0
    assert state.observed_at == 14.0
    assert state.screen_age(now=17.5) == 7.5
    state.update_screen(Screen.VILLAGE, 0.9, now=20.0)
    assert state.screen_since == 20.0
    assert state.screen_age(now=20.0) == 0.0
    state.update_screen("village", 0.95, now=26.0)
    assert state.screen_since == 20.0
    assert state.screen_age(now=26.0) == 6.0
    # A clock that went backwards never yields a negative age.
    assert state.screen_age(now=1.0) == 0.0


def test_update_screen_accepts_the_string_value_and_rejects_unknown_names():
    state = GameState()
    state.update_screen("battle", 1, now=2)
    assert state.screen is Screen.BATTLE
    with pytest.raises(ValueError):
        state.update_screen("castle", 1.0, now=3)


def test_town_hall_level_can_be_set_by_a_later_stage():
    state = GameState(town_hall_level=11)
    assert state.town_hall_level == 11
