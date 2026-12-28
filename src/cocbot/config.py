"""Loading and validating the configuration (TOML)."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path

from cocbot.apprentice_config import ApprenticeConfig, parse_apprentice
from cocbot.castle_config import CastleConfig, parse_castle
from cocbot.equipment_config import EquipmentConfig, parse_equipment
from cocbot.errors import ConfigError
from cocbot.farm_config import FarmConfig, parse_farm
from cocbot.gaps_config import EdgePointsConfig, GapsConfig, parse_edge_points, parse_gaps
from cocbot.geometry import Size
from cocbot.opponent_config import OpponentConfig, parse_opponent
from cocbot.rewards_config import RewardsConfig, parse_rewards
from cocbot.supervisor_config import SupervisorConfig, parse_supervisor
from cocbot.upgrade_config import UpgradeConfig, parse_upgrade
from cocbot.watchdog_config import WatchdogConfig, parse_watchdog
from cocbot.zap_config import ZapConfig, parse_zap

_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
_SERIAL_RE = re.compile(r"emulator-\d{4,5}|127\.0\.0\.1:\d{4,5}")
_PACKAGE_RE = re.compile(r"[A-Za-z0-9_.]+")
_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
BACKENDS = ("window", "emulator")
_MAX_TITLE_PREFIX = 64
# Hard cap of "next" taps in one scout run, whatever the configuration or the caller says.
# One village in five is good (23.12.: 9 of 42), and none came in 21 (22:03).
MAX_SCOUT_NEXT = 60


@dataclass(frozen=True)
class BotConfig:
    backend: str
    # `cocbot run` first reads town hall and storages in the game (``account``).
    detect_account: bool


@dataclass(frozen=True)
class WindowConfig:
    title_prefix: str
    width: int
    height: int
    launcher_path: Path
    settle_s: float


@dataclass(frozen=True)
class EmulatorConfig:
    ldconsole_path: Path
    adb_path: Path
    instance_name: str
    protected_instances: tuple[str, ...]
    width: int
    height: int
    dpi: int
    adb_serial: str


@dataclass(frozen=True)
class TimeoutConfig:
    command_s: float
    screenshot_s: float
    boot_s: float
    poll_interval_s: float


@dataclass(frozen=True)
class CaptureConfig:
    dir: Path
    screenshot_retries: int
    retry_backoff_s: float


@dataclass(frozen=True)
class GameConfig:
    package: str
    launch_timeout_s: float
    stop_timeout_s: float


@dataclass(frozen=True)
class VisionConfig:
    screens_file: Path
    min_score: float
    ambiguity_margin: float


@dataclass(frozen=True)
class VillageConfig:
    layout_file: Path
    collect_enabled: bool
    collect_interval_s: float
    settle_s: float
    max_taps_per_pass: int
    after_tap_s: float
    no_effect_backoff_s: float
    hud_zoom_interval_s: float


@dataclass(frozen=True)
class ScoutConfig:
    layout_file: Path
    max_next: int
    poll_interval_s: float
    tap_min_interval_s: float
    tap_retries: int
    open_timeout_s: float
    react_timeout_s: float
    search_timeout_s: float
    loot_timeout_s: float
    next_deadline_s: float
    home_timeout_s: float


@dataclass(frozen=True)
class AttackConfig:
    layout_file: Path
    battle_file: Path
    plan_file: Path
    trial_file: Path | None
    min_loot: int
    reward_file: Path


@dataclass(frozen=True)
class LoggingConfig:
    level: str
    dir: Path
    max_bytes: int
    backup_count: int


@dataclass(frozen=True)
class Config:
    bot: BotConfig
    window: WindowConfig
    emulator: EmulatorConfig
    timeouts: TimeoutConfig
    capture: CaptureConfig
    game: GameConfig
    supervisor: SupervisorConfig
    watchdog: WatchdogConfig
    vision: VisionConfig
    village: VillageConfig
    scout: ScoutConfig
    attack: AttackConfig
    farm: FarmConfig
    upgrade: UpgradeConfig
    apprentice: ApprenticeConfig
    castle: CastleConfig
    equipment: EquipmentConfig
    zap: ZapConfig
    opponent: OpponentConfig
    gaps: GapsConfig
    edge_points: EdgePointsConfig
    rewards: RewardsConfig
    logging: LoggingConfig
    root: Path

    @property
    def size(self) -> Size:
        """Size of every frame and of the coordinate space, for the selected backend."""
        if self.bot.backend == "window":
            return Size(self.window.width, self.window.height)
        return Size(self.emulator.width, self.emulator.height)


# Sections that a loader of their own reads (items, obstacles, research, night and war _config
# modules): parse_config leaves them to it.
OWN_LOADER_SECTIONS = frozenset({"items", "research", "obstacles", "night", "war"})

_SECTIONS: dict[str, type] = {
    "bot": BotConfig,
    "window": WindowConfig,
    "emulator": EmulatorConfig,
    "timeouts": TimeoutConfig,
    "capture": CaptureConfig,
    "game": GameConfig,
    "supervisor": SupervisorConfig,
    "watchdog": WatchdogConfig,
    "vision": VisionConfig,
    "village": VillageConfig,
    "scout": ScoutConfig,
    "attack": AttackConfig,
    "farm": FarmConfig,
    "upgrade": UpgradeConfig,
    "apprentice": ApprenticeConfig,
    "castle": CastleConfig,
    "equipment": EquipmentConfig,
    "zap": ZapConfig,
    "opponent": OpponentConfig,
    "gaps": GapsConfig,
    "edge_points": EdgePointsConfig,
    "rewards": RewardsConfig,
    "logging": LoggingConfig,
}


class _Section:
    """Typed, validating access to one TOML table. Error messages name ``section.key``."""

    def __init__(self, name: str, table: object, cls: type, root: Path) -> None:
        if not isinstance(table, Mapping):
            raise ConfigError(f"{name}: must be a table")
        self._name = name
        self._table = table
        self._root = root
        allowed = [f.name for f in fields(cls) if f.metadata.get("key", True)]
        for key in table:
            if key not in allowed:
                raise ConfigError(f"{name}.{key}: unknown key")
        for key in allowed:
            if key not in table:
                raise ConfigError(f"{name}.{key}: missing key")

    def _fail(self, key: str, message: str) -> ConfigError:
        return ConfigError(f"{self._name}.{key}: {message}")

    def string(self, key: str, *, allow_empty: bool = False) -> str:
        value = self._table[key]
        if type(value) is not str:
            raise self._fail(key, f"must be a string, got {type(value).__name__}")
        if not value and not allow_empty:
            raise self._fail(key, "must not be empty")
        return value

    def path(self, key: str) -> Path:
        value = Path(self.string(key))
        return value if value.is_absolute() else self._root / value

    def boolean(self, key: str) -> bool:
        value = self._table[key]
        if type(value) is not bool:
            raise self._fail(key, f"must be true or false, got {type(value).__name__}")
        return value

    def integer(self, key: str, low: int, high: int | None = None) -> int:
        value = self._table[key]
        if type(value) is not int:
            raise self._fail(key, f"must be an integer, got {type(value).__name__}")
        if value < low or (high is not None and value > high):
            limit = f"between {low} and {high}" if high is not None else f"at least {low}"
            raise self._fail(key, f"must be {limit}, got {value}")
        return value

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float:
        value = self._table[key]
        if type(value) not in (int, float):
            raise self._fail(key, f"must be a number, got {type(value).__name__}")
        number = float(value)
        above_low = number > low if low_open else number >= low
        if not (above_low and number <= high):  # also rejects NaN
            opening = "(" if low_open else "["
            raise self._fail(key, f"must be in {opening}{low:g}, {high:g}], got {value}")
        return number

    def string_list(self, key: str) -> tuple[str, ...]:
        value = self._table[key]
        if type(value) is not list:
            raise self._fail(key, f"must be a list of strings, got {type(value).__name__}")
        for item in value:
            if type(item) is not str or not item:
                raise self._fail(key, "must contain only non-empty strings")
        return tuple(value)

    def table(self, key: str, cls: type) -> "_Section":
        """The nested table ``key``, read with the keys of ``cls``."""
        return _Section(f"{self._name}.{key}", self._table[key], cls, self._root)


def _parse_bot(section: _Section) -> BotConfig:
    backend = section.string("backend")
    if backend not in BACKENDS:
        raise section._fail("backend", f"must be one of {', '.join(BACKENDS)}")
    return BotConfig(backend=backend, detect_account=section.boolean("detect_account"))


def _parse_window(section: _Section) -> WindowConfig:
    prefix = section.string("title_prefix")
    if len(prefix) > _MAX_TITLE_PREFIX or not prefix.isprintable():
        raise section._fail("title_prefix", f"must be 1-{_MAX_TITLE_PREFIX} printable characters")
    width = section.integer("width", 640, 3840)
    height = section.integer("height", 360, 2160)
    if width <= height:
        raise section._fail(
            "width", f"must be greater than height (landscape), got {width}x{height}"
        )
    return WindowConfig(
        title_prefix=prefix,
        width=width,
        height=height,
        launcher_path=section.path("launcher_path"),
        settle_s=section.number("settle_s", 0, 10),
    )


def _parse_emulator(section: _Section) -> EmulatorConfig:
    name = section.string("instance_name", allow_empty=True)
    if not _NAME_RE.fullmatch(name):
        raise section._fail("instance_name", "must be 1-32 characters of A-Z, a-z, 0-9, _ or -")
    protected = section.string_list("protected_instances")
    if name.lower() in {item.lower() for item in protected}:
        raise section._fail("instance_name", f"{name!r} is a protected instance")
    width = section.integer("width", 320, 3840)
    height = section.integer("height", 320, 3840)
    if width <= height:
        raise section._fail(
            "width", f"must be greater than height (landscape), got {width}x{height}"
        )
    serial = section.string("adb_serial", allow_empty=True)
    if serial and not _SERIAL_RE.fullmatch(serial):
        raise section._fail("adb_serial", "must be empty, emulator-<port> or 127.0.0.1:<port>")
    return EmulatorConfig(
        ldconsole_path=section.path("ldconsole_path"),
        adb_path=section.path("adb_path"),
        instance_name=name,
        protected_instances=protected,
        width=width,
        height=height,
        dpi=section.integer("dpi", 120, 640),
        adb_serial=serial,
    )


def _parse_timeouts(section: _Section) -> TimeoutConfig:
    values = {f.name: section.number(f.name, 0, 600, low_open=True) for f in fields(TimeoutConfig)}
    return TimeoutConfig(**values)


def _parse_capture(section: _Section) -> CaptureConfig:
    return CaptureConfig(
        dir=section.path("dir"),
        screenshot_retries=section.integer("screenshot_retries", 0, 10),
        retry_backoff_s=section.number("retry_backoff_s", 0, 30),
    )


def _parse_game(section: _Section) -> GameConfig:
    package = section.string("package")
    if not _PACKAGE_RE.fullmatch(package):
        raise section._fail("package", "must contain only letters, digits, _ and .")
    return GameConfig(
        package=package,
        launch_timeout_s=section.number("launch_timeout_s", 0, 600, low_open=True),
        stop_timeout_s=section.number("stop_timeout_s", 0, 600, low_open=True),
    )


def _parse_vision(section: _Section) -> VisionConfig:
    return VisionConfig(
        screens_file=section.path("screens_file"),
        min_score=section.number("min_score", 0, 1, low_open=True),
        ambiguity_margin=section.number("ambiguity_margin", 0, 0.5),
    )


def _parse_village(section: _Section) -> VillageConfig:
    return VillageConfig(
        layout_file=section.path("layout_file"),
        collect_enabled=section.boolean("collect_enabled"),
        collect_interval_s=section.number("collect_interval_s", 0, 3600, low_open=True),
        settle_s=section.number("settle_s", 0, 60),
        max_taps_per_pass=section.integer("max_taps_per_pass", 1, 5),
        after_tap_s=section.number("after_tap_s", 0, 10, low_open=True),
        no_effect_backoff_s=section.number("no_effect_backoff_s", 0, 86400, low_open=True),
        hud_zoom_interval_s=section.number("hud_zoom_interval_s", 0, 3600),
    )


def _parse_scout(section: _Section) -> ScoutConfig:
    def seconds(key: str, high: float) -> float:
        return section.number(key, 0, high, low_open=True)

    return ScoutConfig(
        layout_file=section.path("layout_file"),
        max_next=section.integer("max_next", 0, MAX_SCOUT_NEXT),
        poll_interval_s=seconds("poll_interval_s", 5),
        tap_min_interval_s=seconds("tap_min_interval_s", 60),
        tap_retries=section.integer("tap_retries", 0, 3),
        open_timeout_s=seconds("open_timeout_s", 60),
        react_timeout_s=seconds("react_timeout_s", 30),
        search_timeout_s=seconds("search_timeout_s", 300),
        loot_timeout_s=seconds("loot_timeout_s", 20),
        next_deadline_s=seconds("next_deadline_s", 25),
        home_timeout_s=seconds("home_timeout_s", 300),
    )


def _parse_attack(section: _Section) -> AttackConfig:
    return AttackConfig(
        layout_file=section.path("layout_file"),
        battle_file=section.path("battle_file"),
        plan_file=section.path("plan_file"),
        trial_file=section.path("trial_file") if section._table["trial_file"] != "" else None,
        min_loot=section.integer("min_loot", 0, 100_000_000),
        reward_file=section.path("reward_file"),
    )


def _parse_logging(section: _Section) -> LoggingConfig:
    level = section.string("level")
    if level not in _LEVELS:
        raise section._fail("level", f"must be one of {', '.join(_LEVELS)}")
    return LoggingConfig(
        level=level,
        dir=section.path("dir"),
        max_bytes=section.integer("max_bytes", 10000),
        backup_count=section.integer("backup_count", 1, 50),
    )


def parse_config(data: Mapping[str, object], root: Path) -> Config:
    """Validate already-parsed TOML data. Pure: touches neither files nor processes."""
    if not isinstance(data, Mapping):
        raise ConfigError("configuration must be a table")
    for name in data:
        if name not in _SECTIONS and name not in OWN_LOADER_SECTIONS:
            raise ConfigError(f"{name}: unknown section")
    for name in _SECTIONS:
        if name not in data:
            raise ConfigError(f"{name}: missing section")

    def section(name: str) -> _Section:
        return _Section(name, data[name], _SECTIONS[name], root)

    return Config(
        bot=_parse_bot(section("bot")),
        window=_parse_window(section("window")),
        emulator=_parse_emulator(section("emulator")),
        timeouts=_parse_timeouts(section("timeouts")),
        capture=_parse_capture(section("capture")),
        game=_parse_game(section("game")),
        supervisor=parse_supervisor(section("supervisor")),
        watchdog=parse_watchdog(section("watchdog")),
        vision=_parse_vision(section("vision")),
        village=_parse_village(section("village")),
        scout=_parse_scout(section("scout")),
        attack=_parse_attack(section("attack")),
        farm=parse_farm(section("farm")),
        upgrade=parse_upgrade(section("upgrade")),
        apprentice=parse_apprentice(section("apprentice")),
        castle=parse_castle(section("castle")),
        equipment=parse_equipment(section("equipment")),
        zap=parse_zap(section("zap")),
        opponent=parse_opponent(section("opponent")),
        gaps=parse_gaps(section("gaps")),
        edge_points=parse_edge_points(section("edge_points")),
        rewards=parse_rewards(section("rewards")),
        logging=_parse_logging(section("logging")),
        root=root,
    )


def find_root(start: Path | None = None) -> Path:
    """Return the project root: the directory that contains ``config/default.toml``."""
    origin = (start if start is not None else Path.cwd()).resolve()
    for candidate in (origin, *origin.parents):
        if (candidate / "config" / "default.toml").is_file():
            return candidate
    fallback = Path(__file__).resolve().parents[2]
    if (fallback / "config" / "default.toml").is_file():
        return fallback
    raise ConfigError(f"config/default.toml not found in {origin} or any parent directory")


def _read_toml(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc


def _deep_merge(base: dict[str, object], override: Mapping[str, object]) -> dict[str, object]:
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, Mapping):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def load_config(config_path: Path | None = None, *, root: Path | None = None) -> Config:
    """Load ``config/default.toml`` and merge one override file over it: ``config_path``
    when given, else ``config/local.toml`` when present."""
    root = root if root is not None else find_root()
    data = _read_toml(root / "config" / "default.toml")
    local = root / "config" / "local.toml"
    override = Path(config_path) if config_path is not None else local
    if config_path is not None or local.is_file():
        data = _deep_merge(data, _read_toml(override))
    return parse_config(data, root)
