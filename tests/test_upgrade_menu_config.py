"""``[upgrade.menu]``: safe defaults and the rules between its keys."""

import pytest

from cocbot.config import parse_config
from cocbot.errors import ConfigError


def menu(tmp_path, default_data, **changes):
    default_data["upgrade"]["menu"].update(changes)
    return parse_config(default_data, tmp_path).upgrade.menu


def test_the_defaults_are_off_and_only_decide(tmp_path, default_data):
    cfg = menu(tmp_path, default_data)
    assert (cfg.enabled, cfg.decide_only, cfg.supervised) == (False, True, False)
    assert (cfg.menu_max_total, cfg.menu_max_per_hour, cfg.menu_retry_s) == (2, 3, 21600)
    assert (cfg.heroes, cfg.heroes_max_busy) == (True, 1)
    # The free "New" rows are on (the user's order of 22.12.), on their own.
    assert (cfg.new_buildings, cfg.new_free, cfg.menu_walls) == (False, True, False)
    assert (cfg.town_hall, cfg.town_hall_max_price) == (False, 0)
    assert [cfg.reserve(name) for name in ("gold", "elixir", "dark_elixir")] == [0, 0, 0]
    assert cfg.priority_file == tmp_path / "config" / "upgrade_priority.toml"
    assert (cfg.walls_first_when_full, cfg.use_wall_rings, cfg.walls) == (False, False, False)
    assert (cfg.walls_select_row, cfg.walls_keep_builder) == (False, False)
    assert (cfg.walls_until_fraction, cfg.walls_max_per_call, cfg.walls_max_per_hour) == (
        0.5,
        20,
        60,
    )


def test_the_free_new_rows_need_no_new_buildings(tmp_path, default_data):
    cfg = menu(tmp_path, default_data, new_free=True, new_buildings=False)
    assert cfg.new_free and not cfg.new_buildings
    assert not menu(tmp_path, default_data, new_free=False).new_free


def test_walls_first_alone_turns_the_menu_walls_on(tmp_path, default_data):
    cfg = menu(tmp_path, default_data, walls_first_when_full=True)
    assert cfg.walls and not cfg.menu_walls
    assert menu(tmp_path, default_data, menu_walls=True).walls


def test_the_reserves_are_per_resource(tmp_path, default_data):
    cfg = menu(tmp_path, default_data, reserve_gold=1, reserve_elixir=2, reserve_dark=3)
    assert [cfg.reserve(name) for name in ("gold", "elixir", "dark_elixir", "gem")] == [1, 2, 3, 0]


def test_more_than_two_purchases_need_the_supervised_milestone(tmp_path, default_data):
    with pytest.raises(ConfigError, match="upgrade.menu.menu_max_total"):
        menu(tmp_path, default_data, menu_max_total=3)
    assert menu(tmp_path, default_data, menu_max_total=3, supervised=True).menu_max_total == 3


@pytest.mark.parametrize(
    ("changes", "key"),
    [
        ({"town_hall": True, "supervised": True}, "town_hall"),
        ({"town_hall": True, "town_hall_max_price": 5_000_000}, "town_hall"),
        ({"menu_max_total": 0}, "menu_max_total"),
        ({"menu_max_per_hour": 11}, "menu_max_per_hour"),
        ({"menu_retry_s": 10}, "menu_retry_s"),
        ({"heroes_max_busy": 0}, "heroes_max_busy"),
        ({"reserve_dark": -1}, "reserve_dark"),
        ({"enabled": 1}, "enabled"),
        ({"open": [1097, 584]}, "open"),
        ({"walls_until_fraction": 1.5}, "walls_until_fraction"),
        ({"walls_max_per_call": 0}, "walls_max_per_call"),
        ({"walls_max_per_call": 51}, "walls_max_per_call"),
        ({"walls_max_per_hour": 301}, "walls_max_per_hour"),
        ({"use_wall_rings": "yes"}, "use_wall_rings"),
        ({"walls_select_row": 1}, "walls_select_row"),
        ({"walls_only": 1}, "walls_only"),
        ({"walls_first_when_full": 1}, "walls_first_when_full"),
    ],
)
def test_wrong_settings_are_refused(tmp_path, default_data, changes, key):
    with pytest.raises(ConfigError, match=f"upgrade.menu.{key}"):
        menu(tmp_path, default_data, **changes)


def test_a_missing_key_is_refused(tmp_path, default_data):
    del default_data["upgrade"]["menu"]["decide_only"]
    with pytest.raises(ConfigError, match="upgrade.menu.decide_only: missing key"):
        parse_config(default_data, tmp_path)


def test_the_town_hall_with_a_ceiling_after_the_milestone_is_accepted(tmp_path, default_data):
    cfg = menu(
        tmp_path, default_data, town_hall=True, supervised=True, town_hall_max_price=5_000_000
    )
    assert (cfg.town_hall, cfg.town_hall_max_price) == (True, 5_000_000)


def test_walls_only_is_off_and_turns_everything_else_off(tmp_path, default_data):
    assert not menu(tmp_path, default_data).walls_only
    cfg = menu(
        tmp_path, default_data, walls_only=True, supervised=True, new_buildings=True,
        town_hall=True, town_hall_max_price=5_000_000, walls_keep_builder=True,
        walls_until_fraction=0.3, reserve_gold=7,
    )  # fmt: skip
    # On by itself: neither enabled nor decide_only has to be changed.
    assert (cfg.enabled, cfg.decide_only, cfg.walls, cfg.walls_first_when_full) == (
        True, False, True, True,
    )  # fmt: skip
    assert not (cfg.heroes or cfg.new_buildings or cfg.new_free or cfg.town_hall)
    assert not cfg.walls_keep_builder
    assert (cfg.walls_until_fraction, cfg.reserve_gold, cfg.walls_max_per_hour) == (0.3, 7, 60)
