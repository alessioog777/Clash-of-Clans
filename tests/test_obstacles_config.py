"""``[obstacles]``: off and dry by default, every key checked, local.toml merged over it."""

import shutil
from pathlib import Path

import pytest

from cocbot.config import load_config
from cocbot.errors import ConfigError
from cocbot.obstacles_config import load_obstacles_config

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def root(tmp_path):
    (tmp_path / "config").mkdir()
    shutil.copyfile(REPO_ROOT / "config" / "obstacles.toml", tmp_path / "config" / "obstacles.toml")
    return tmp_path


def test_the_committed_file_is_off_and_dry(root):
    cfg = load_obstacles_config(root)
    assert (cfg.enabled, cfg.dry_run, cfg.max_per_call, cfg.max_per_day) == (False, True, 3, 30)
    assert cfg.reserve == {"gold": 0, "elixir": 0}
    assert not cfg.remove_event_trees


def test_event_trees_on_request_raise_only_their_own_price_limit(root):
    assert load_obstacles_config(root).max_price_of("clashmas_tree") == 10_000
    local = root / "config" / "local.toml"
    local.write_text("[obstacles]\nremove_event_trees = true\n", encoding="utf-8")
    cfg = load_obstacles_config(root)
    assert (cfg.max_price_of("clashmas_tree"), cfg.max_price_of("tree")) == (25_000, 10_000)


def test_local_toml_is_merged_over_it(root):
    local = root / "config" / "local.toml"
    local.write_text("[obstacles]\nenabled = true\nmax_price = 500\n", encoding="utf-8")
    cfg = load_obstacles_config(root)
    assert (cfg.enabled, cfg.dry_run, cfg.max_price) == (True, True, 500)


def test_load_config_leaves_the_section_to_its_own_loader(tmp_path):
    override = tmp_path / "local.toml"
    override.write_text("[obstacles]\nenabled = true\n", encoding="utf-8")
    load_config(override, root=REPO_ROOT)
    assert load_obstacles_config(REPO_ROOT, override).enabled


@pytest.mark.parametrize(
    "line",
    [
        "max_per_call = 0",
        "max_per_call = 11",
        "max_per_day = 101",
        "max_price = 0",
        "max_price = 100001",
        "interval_s = 299",
        "min_free_builders = 0",
        "reserve_gold = -1",
        "dry_run = 1",
        "remove_event_trees = 1",
        "gems = true",
    ],
)
def test_a_wrong_key_is_named(root, line):
    local = root / "config" / "local.toml"
    local.write_text(f"[obstacles]\n{line}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=line.split()[0]):
        load_obstacles_config(root)
