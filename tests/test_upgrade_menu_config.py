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
    assert (cfg.new_buildings, cfg.new_free, cfg.menu_walls) == (False, False, False)
    assert (cfg.town_hall, cfg.town_hall_max_price) == (False, 0)
    assert [cfg.reserve(name) for name in ("gold", "elixir", "dark_elixir")] == [0, 0, 0]
    assert cfg.priority_file == tmp_path / "config" / "upgrade_priority.toml"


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
        ({"new_free": True}, "new_free"),
        ({"town_hall": True, "supervised": True}, "town_hall"),
        ({"town_hall": True, "town_hall_max_price": 5_000_000}, "town_hall"),
        ({"menu_max_total": 0}, "menu_max_total"),
        ({"menu_max_per_hour": 11}, "menu_max_per_hour"),
        ({"menu_retry_s": 10}, "menu_retry_s"),
        ({"heroes_max_busy": 0}, "heroes_max_busy"),
        ({"reserve_dark": -1}, "reserve_dark"),
        ({"enabled": 1}, "enabled"),
        ({"open": [1097, 584]}, "open"),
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
