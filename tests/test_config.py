import copy
import shutil
import tomllib
from pathlib import Path

import pytest
from conftest import DEFAULT_TOML, REPO_ROOT, SCREENS_TOML

from cocbot.config import find_root, load_config, parse_config
from cocbot.errors import ConfigError
from cocbot.geometry import Size
from cocbot.vision import TEMPLATES_DIR, load_screens


def make_root(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    shutil.copyfile(DEFAULT_TOML, tmp_path / "config" / "default.toml")
    return tmp_path


def test_committed_default_config_is_valid(default_data):
    config = parse_config(default_data, REPO_ROOT)
    assert config.emulator.instance_name == "CocBot"
    assert config.emulator.protected_instances == ("LDPlayer",)
    assert config.bot.backend == "window"
    assert config.size == Size(1200, 750)
    assert (config.emulator.width, config.emulator.height) == (1280, 720)
    assert config.emulator.dpi == 240
    assert config.emulator.adb_serial == ""
    assert config.emulator.adb_path == Path("C:/LDPlayer/adb.exe")
    assert config.game.package == "com.supercell.clashofclans"
    assert config.capture.dir == REPO_ROOT / "captures"
    assert config.vision.screens_file == SCREENS_TOML
    assert config.logging.dir == REPO_ROOT / "logs"
    assert config.root == REPO_ROOT
    assert (config.game.launch_timeout_s, config.game.stop_timeout_s) == (90, 10)
    assert config.supervisor.tick_interval_s == 2
    watchdog = config.watchdog
    assert (watchdog.unknown_screen_s, watchdog.frozen_s) == (300, 180)
    assert (watchdog.not_foreground_s, watchdog.device_lost_s) == (20, 30)
    assert (watchdog.max_game_restarts, watchdog.max_emulator_restarts) == (3, 2)
    assert watchdog.healthy_reset_s == 600


def test_committed_screens_file_is_for_the_window_backend_only(default_data):
    config = parse_config(default_data, REPO_ROOT)
    assert config.bot.backend == "window"
    definitions = load_screens(SCREENS_TOML, TEMPLATES_DIR, config.vision, config.size)
    assert [definition.screen.value for definition in definitions] == [
        "village",
        "loading",
        "popup",
        "upgrade_dialog",
        "builder_menu",
        "placement",
        "th_blocked",
        "system_dialog",
        "disconnected",
        "rate_dialog",
        "connection_lost",
        "notification_popup",
        "welcome_back",
        "attacked",
        "star_bonus",
        "attack_menu",
        "army_window",
        "army_editor",
        "attack_search",
        "battle",
        "scout",
        "battle_active",
        "reward_popup",
        "battle_result",
        "bonus_chest",
        "chest_reward",
        "card_pack",
        "season_bank",
        "event_talk",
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
    default_data["bot"]["backend"] = "emulator"
    emulator = parse_config(default_data, REPO_ROOT)
    assert load_screens(SCREENS_TOML, TEMPLATES_DIR, emulator.vision, emulator.size) == []


def test_load_config_reads_default_file(tmp_path):
    root = make_root(tmp_path)
    config = load_config(root=root)
    assert config.root == root
    assert config.timeouts.boot_s == 180
    assert config.capture.dir == root / "captures"


def test_local_override_is_deep_merged(tmp_path):
    root = make_root(tmp_path)
    (root / "config" / "local.toml").write_text(
        '[emulator]\ninstance_name = "Farm-2"\n\n[timeouts]\nboot_s = 240\n', encoding="utf-8"
    )
    config = load_config(root=root)
    assert config.emulator.instance_name == "Farm-2"
    assert config.timeouts.boot_s == 240
    # Keys that the override does not mention keep their default value.
    assert config.emulator.width == 1280
    assert config.timeouts.command_s == 15


def test_local_may_hold_the_sections_of_their_own_loaders(tmp_path):
    # Live 22.12.: [research] in local.toml stopped `cocbot run` with "unknown section".
    root = make_root(tmp_path)
    (root / "config" / "local.toml").write_text(
        "[research]\nenabled = true\n\n[items]\ndry_run = false\n\n[timeouts]\nboot_s = 240\n",
        encoding="utf-8",
    )
    config = load_config(root=root)
    assert config.timeouts.boot_s == 240


def test_an_unknown_section_in_local_is_still_refused(tmp_path):
    root = make_root(tmp_path)
    (root / "config" / "local.toml").write_text("[nonsense]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="nonsense: unknown section"):
        load_config(root=root)


def test_explicit_config_path_wins_over_local(tmp_path):
    root = make_root(tmp_path)
    (root / "config" / "local.toml").write_text(
        '[emulator]\ninstance_name = "FromLocal"\n', encoding="utf-8"
    )
    explicit = tmp_path / "other.toml"
    explicit.write_text('[emulator]\nadb_serial = "emulator-5556"\n', encoding="utf-8")
    config = load_config(explicit, root=root)
    assert config.emulator.adb_serial == "emulator-5556"
    assert config.emulator.instance_name == "CocBot"


def test_missing_explicit_config_file(tmp_path):
    root = make_root(tmp_path)
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "missing.toml", root=root)


def test_invalid_toml_is_a_config_error(tmp_path):
    root = make_root(tmp_path)
    (root / "config" / "local.toml").write_text("[emulator\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(root=root)


def test_find_root_walks_up_from_a_subdirectory(tmp_path):
    root = make_root(tmp_path)
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    assert find_root(nested) == root.resolve()


def test_find_root_uses_cwd(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    monkeypatch.chdir(root)
    assert find_root() == root.resolve()


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("emulator", "bogus", 1),
        ("emulator", "width", "1280"),
        ("emulator", "width", 1280.0),
        ("emulator", "width", True),
        ("emulator", "dpi", True),
        ("emulator", "dpi", 100),
        ("emulator", "height", 100),
        ("emulator", "instance_name", ""),
        ("emulator", "instance_name", "Cöc"),
        ("emulator", "instance_name", "Coc Bot"),
        ("emulator", "instance_name", "x" * 33),
        ("emulator", "instance_name", "LDPlayer"),
        ("emulator", "instance_name", "ldplayer"),
        ("emulator", "instance_name", 5),
        ("emulator", "protected_instances", "LDPlayer"),
        ("emulator", "protected_instances", [1]),
        ("emulator", "adb_serial", "emulator-5554; reboot"),
        ("emulator", "adb_serial", "192.168.1.5:5555"),
        ("emulator", "adb_path", 3),
        ("timeouts", "command_s", 0),
        ("timeouts", "command_s", True),
        ("timeouts", "boot_s", 601),
        ("timeouts", "screenshot_s", -1),
        ("timeouts", "poll_interval_s", "2"),
        ("capture", "screenshot_retries", 11),
        ("capture", "screenshot_retries", -1),
        ("capture", "screenshot_retries", True),
        ("capture", "retry_backoff_s", 31),
        ("game", "package", "com.example; rm -rf /"),
        ("game", "package", "com.example$(id)"),
        ("game", "package", ""),
        ("game", "launch_timeout_s", 0),
        ("game", "launch_timeout_s", 601),
        ("game", "launch_timeout_s", "90"),
        ("game", "stop_timeout_s", -1),
        ("game", "stop_timeout_s", True),
        ("supervisor", "tick_interval_s", 0),
        ("supervisor", "tick_interval_s", 61),
        ("supervisor", "tick_interval_s", float("nan")),
        ("supervisor", "bogus", 1),
        ("watchdog", "unknown_screen_s", 0),
        ("watchdog", "frozen_s", -5),
        ("watchdog", "not_foreground_s", 86401),
        ("watchdog", "device_lost_s", "30"),
        ("watchdog", "healthy_reset_s", 0),
        ("watchdog", "healthy_reset_s", True),
        ("watchdog", "max_game_restarts", -1),
        ("watchdog", "max_game_restarts", 21),
        ("watchdog", "max_game_restarts", 1.5),
        ("watchdog", "max_emulator_restarts", 11),
        ("watchdog", "max_emulator_restarts", True),
        ("supervisor", "tap_cooldown_s", 0),
        ("supervisor", "tap_cooldown_s", 601),
        ("supervisor", "tap_cooldown_s", "20"),
        ("watchdog", "stuck_screen_s", 0),
        ("watchdog", "stuck_screen_s", 86401),
        ("watchdog", "stuck_screen_s", True),
        ("village", "bogus", 1),
        ("village", "layout_file", 5),
        ("village", "collect_enabled", 1),
        ("village", "collect_enabled", "true"),
        ("village", "collect_interval_s", 0),
        ("village", "collect_interval_s", 3601),
        ("village", "settle_s", -1),
        ("village", "settle_s", 61),
        ("village", "max_taps_per_pass", 0),
        ("village", "max_taps_per_pass", 6),
        ("village", "max_taps_per_pass", 2.0),
        ("village", "max_taps_per_pass", True),
        ("village", "after_tap_s", 0),
        ("village", "after_tap_s", 11),
        ("village", "no_effect_backoff_s", 0),
        ("village", "no_effect_backoff_s", 86401),
        ("village", "no_effect_backoff_s", float("nan")),
        ("vision", "min_score", 0),
        ("vision", "min_score", 1.5),
        ("vision", "min_score", float("nan")),
        ("vision", "ambiguity_margin", 0.6),
        ("vision", "ambiguity_margin", -0.1),
        ("logging", "level", "TRACE"),
        ("logging", "max_bytes", 9999),
        ("logging", "backup_count", 0),
        ("logging", "backup_count", 51),
    ],
)
def test_invalid_value_names_the_key(default_data, tmp_path, section, key, value):
    default_data[section][key] = value
    with pytest.raises(ConfigError) as info:
        parse_config(default_data, tmp_path)
    assert f"{section}.{key}" in str(info.value)


def test_portrait_size_is_rejected(default_data, tmp_path):
    default_data["emulator"]["width"] = 720
    default_data["emulator"]["height"] = 1280
    with pytest.raises(ConfigError, match=r"emulator\.width"):
        parse_config(default_data, tmp_path)


def test_square_size_is_rejected(default_data, tmp_path):
    default_data["emulator"]["width"] = 720
    default_data["emulator"]["height"] = 720
    with pytest.raises(ConfigError, match=r"emulator\.width"):
        parse_config(default_data, tmp_path)


def test_unknown_section_is_rejected(default_data, tmp_path):
    default_data["stealth"] = {}
    with pytest.raises(ConfigError, match="stealth"):
        parse_config(default_data, tmp_path)


def test_missing_section_and_missing_key(default_data, tmp_path):
    without_key = copy.deepcopy(default_data)
    del without_key["game"]["package"]
    with pytest.raises(ConfigError, match=r"game\.package"):
        parse_config(without_key, tmp_path)
    del default_data["vision"]
    with pytest.raises(ConfigError, match="vision"):
        parse_config(default_data, tmp_path)


@pytest.mark.parametrize("name", ["watchdog", "supervisor"])
def test_missing_stage_two_section(default_data, tmp_path, name):
    del default_data[name]
    with pytest.raises(ConfigError, match=f"{name}: missing section"):
        parse_config(default_data, tmp_path)


def test_zero_restart_limits_are_allowed(default_data, tmp_path):
    default_data["watchdog"]["max_game_restarts"] = 0
    default_data["watchdog"]["max_emulator_restarts"] = 0
    config = parse_config(default_data, tmp_path)
    assert config.watchdog.max_game_restarts == 0
    assert config.watchdog.max_emulator_restarts == 0


def test_section_must_be_a_table(default_data, tmp_path):
    default_data["game"] = "com.supercell.clashofclans"
    with pytest.raises(ConfigError, match="game"):
        parse_config(default_data, tmp_path)


def test_config_does_not_require_the_executables_to_exist(default_data, tmp_path):
    default_data["emulator"]["adb_path"] = "tools/no-such-adb.exe"
    config = parse_config(default_data, tmp_path)
    assert config.emulator.adb_path == tmp_path / "tools" / "no-such-adb.exe"


def test_default_file_has_one_comment_line_per_key():
    lines = DEFAULT_TOML.read_text(encoding="utf-8").splitlines()
    with DEFAULT_TOML.open("rb") as handle:
        data = tomllib.load(handle)
    keys = {key for table in data.values() for key in table}
    for number, line in enumerate(lines):
        if line.split(" = ")[0] in keys and " = " in line:
            assert lines[number - 1].startswith("# "), line


def test_window_defaults(default_data):
    config = parse_config(default_data, REPO_ROOT)
    window = config.window
    assert window.title_prefix == "Clash of Clans"
    assert (window.width, window.height) == (1200, 750)
    assert window.launcher_path == Path("C:/Program Files/Google/Play Games/Bootstrapper.exe")
    assert window.settle_s == 0.5


@pytest.mark.parametrize(
    ("backend", "size"), [("window", Size(1200, 750)), ("emulator", Size(1280, 720))]
)
def test_frame_size_follows_the_backend(default_data, tmp_path, backend, size):
    default_data["bot"]["backend"] = backend
    assert parse_config(default_data, tmp_path).size == size


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("bot", "backend", "android"),
        ("bot", "backend", "Window"),
        ("bot", "backend", ""),
        ("bot", "backend", 1),
        ("bot", "bogus", 1),
        ("window", "bogus", 1),
        ("window", "title_prefix", ""),
        ("window", "title_prefix", "x" * 65),
        ("window", "title_prefix", "Clash\nof Clans"),
        ("window", "title_prefix", "Clash\x00"),
        ("window", "title_prefix", 5),
        ("window", "width", 639),
        ("window", "width", 3841),
        ("window", "width", "1200"),
        ("window", "width", 1200.0),
        ("window", "width", True),
        ("window", "height", 359),
        ("window", "height", 2161),
        ("window", "height", True),
        ("window", "launcher_path", 3),
        ("window", "launcher_path", ""),
        ("window", "settle_s", -0.1),
        ("window", "settle_s", 10.5),
        ("window", "settle_s", "0.5"),
        ("window", "settle_s", True),
        ("window", "settle_s", float("nan")),
    ],
)
def test_invalid_backend_or_window_value_names_the_key(default_data, tmp_path, section, key, value):
    default_data[section][key] = value
    with pytest.raises(ConfigError) as info:
        parse_config(default_data, tmp_path)
    assert f"{section}.{key}" in str(info.value)


@pytest.mark.parametrize(("width", "height"), [(750, 1200), (800, 800)])
def test_portrait_or_square_window_is_rejected(default_data, tmp_path, width, height):
    default_data["window"]["width"] = width
    default_data["window"]["height"] = height
    with pytest.raises(ConfigError, match=r"window\.width"):
        parse_config(default_data, tmp_path)


@pytest.mark.parametrize("name", ["bot", "window"])
def test_missing_backend_sections(default_data, tmp_path, name):
    del default_data[name]
    with pytest.raises(ConfigError, match=f"{name}: missing section"):
        parse_config(default_data, tmp_path)


def test_window_edge_values_are_allowed(default_data, tmp_path):
    default_data["window"].update(title_prefix="x" * 64, width=640, height=360, settle_s=0)
    window = parse_config(default_data, tmp_path).window
    assert (window.width, window.height, window.settle_s) == (640, 360, 0)


def test_relative_launcher_path_is_resolved_against_the_root(default_data, tmp_path):
    default_data["window"]["launcher_path"] = "tools/Bootstrapper.exe"
    config = parse_config(default_data, tmp_path)
    assert config.window.launcher_path == tmp_path / "tools" / "Bootstrapper.exe"


def test_stage_2b_defaults(default_data):
    config = parse_config(default_data, REPO_ROOT)
    village = config.village
    assert village.layout_file == REPO_ROOT / "config" / "village.toml"
    assert village.layout_file.is_file()
    assert village.collect_enabled is True
    assert (village.collect_interval_s, village.settle_s) == (30, 3)
    assert (village.max_taps_per_pass, village.after_tap_s) == (3, 1.5)
    assert village.no_effect_backoff_s == 600
    assert config.supervisor.tap_cooldown_s == 20
    assert config.watchdog.stuck_screen_s == 120


@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("village", "collect_enabled"),
        ("village", "layout_file"),
        ("village", "max_taps_per_pass"),
        ("supervisor", "tap_cooldown_s"),
        ("watchdog", "stuck_screen_s"),
    ],
)
def test_stage_2b_keys_are_required(default_data, tmp_path, section, key):
    del default_data[section][key]
    with pytest.raises(ConfigError, match=rf"{section}\.{key}"):
        parse_config(default_data, tmp_path)


def test_the_village_section_is_required(default_data, tmp_path):
    del default_data["village"]
    with pytest.raises(ConfigError, match="village"):
        parse_config(default_data, tmp_path)


def test_stage_3a_defaults(default_data):
    scout = parse_config(default_data, REPO_ROOT).scout
    assert scout.layout_file == REPO_ROOT / "config" / "scout.toml"
    assert scout.layout_file.is_file()
    assert (scout.max_next, scout.tap_retries) == (5, 1)
    assert (scout.poll_interval_s, scout.tap_min_interval_s) == (0.3, 2)
    assert (scout.open_timeout_s, scout.react_timeout_s, scout.search_timeout_s) == (6, 3, 40)
    assert (scout.loot_timeout_s, scout.next_deadline_s, scout.home_timeout_s) == (5, 20, 45)
    # A tap that is repeated or followed by "next" comes after the limiter's interval.
    assert scout.react_timeout_s > scout.tap_min_interval_s
    assert scout.open_timeout_s > scout.tap_min_interval_s


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("bogus", 1),
        ("layout_file", 5),
        ("max_next", -1),
        ("max_next", 61),
        ("max_next", 5.0),
        ("max_next", True),
        ("poll_interval_s", 0),
        ("poll_interval_s", 6),
        ("tap_min_interval_s", 0),
        ("tap_retries", 4),
        ("tap_retries", -1),
        ("open_timeout_s", 0),
        ("react_timeout_s", 31),
        ("search_timeout_s", 301),
        ("loot_timeout_s", 0),
        ("loot_timeout_s", float("nan")),
        # The preparation countdown is 30 s: "next" must be tapped clearly before.
        ("next_deadline_s", 26),
        ("home_timeout_s", "45"),
    ],
)
def test_invalid_scout_value_names_the_key(default_data, tmp_path, key, value):
    default_data["scout"][key] = value
    with pytest.raises(ConfigError) as info:
        parse_config(default_data, tmp_path)
    assert f"scout.{key}" in str(info.value)
