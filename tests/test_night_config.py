"""``[night]``: off and dry by default, every key checked, local.toml merged over it."""

import tomllib
from pathlib import Path

import pytest

from cocbot.config import load_config
from cocbot.errors import ConfigError
from cocbot.night_config import NightConfig, night_config, parse_night

REPO_ROOT = Path(__file__).resolve().parents[1]
TABLE = tomllib.loads((REPO_ROOT / "config" / "default.toml").read_text(encoding="utf-8"))["night"]


def test_the_committed_table_is_off_dry_and_equal_to_the_defaults_in_code():
    cfg = parse_night(TABLE)
    assert (cfg.enabled, cfg.dry_run) == (False, True)
    assert cfg == NightConfig()
    assert cfg.army_camps == 5
    assert parse_night({**TABLE, "army_camps": 6}).army_camps == 6


def test_an_override_is_merged_and_left_alone_by_load_config(tmp_path):
    override = tmp_path / "local.toml"
    override.write_text("[night]\nenabled = true\ngold_reserve = 500\n", encoding="utf-8")
    load_config(override, root=REPO_ROOT)
    cfg = night_config(override, root=REPO_ROOT)
    assert (cfg.enabled, cfg.dry_run, cfg.gold_reserve) == (True, True, 500)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", 1),
        ("interval_s", 299),
        ("army_camps", 4),
        ("army_camps", 7),
        ("max_battles_per_trip", 7),
        ("max_battles_per_day", 21),
        ("hero_hold_s", -1),
        ("hero_hold_s", 46),
        ("hero_hold_s", True),
        ("hero_hold_every", 0),
        ("hero_hold_usual_s", 46),
        ("full_fraction", 1.1),
        ("gold_reserve", -1),
        ("elixir_capacity", "much"),
        ("upgrade_order", ["town_hall"]),
        ("upgrade_order", ["wall"]),
        ("upgrade_order", ["cannon", "cannon"]),
        ("lab_order", ["archer"]),
        ("troops", ["night_witch"]),
        ("troops", ["archer"] * 6),
        ("troops_usual", ["night_witch"] * 7),
        ("troops_every", 0),
        ("witches_after_s", 15.5),
        ("witches_every", 0),
        ("gems", True),
    ],
)
def test_a_wrong_value_names_its_key(key, value):
    with pytest.raises(ConfigError, match=f"night.{key}"):
        parse_night({**TABLE, key: value})


def test_a_troop_may_be_named_for_several_cards():
    army = ["night_witch", "cannon_cart"] * 3
    assert parse_night({**TABLE, "troops": army}).troops == tuple(army)


def test_a_missing_key_is_refused():
    with pytest.raises(ConfigError, match="night.dry_run"):
        parse_night({key: value for key, value in TABLE.items() if key != "dry_run"})


def test_full_only_when_the_capacity_is_known():
    cfg = NightConfig(gold_capacity=1000)
    assert cfg.full("gold", 980) and not cfg.full("gold", 979)
    assert not cfg.full("gold", None)
    assert not cfg.full("elixir", 10**9) and not cfg.full("gem", 5)
