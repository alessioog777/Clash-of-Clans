"""The ``[night]`` table: the trips to the night village (``config/default.toml``).

A ``[night]`` table in the override file (``config/local.toml``, or the ``--config`` file)
is merged over it key by key. Off and dry by default. What may never be paid (gems) or be
tapped (Shop, chat, the bag ...) is code, not configuration.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from cocbot.config import _deep_merge, _read_toml, _Section, find_root
from cocbot.errors import ConfigError

DEFAULT_FILE = Path("config") / "default.toml"
INTERVAL_S = (300, 7 * 86400)
MAX_BATTLES_PER_TRIP = 6
MAX_BATTLES_PER_DAY = 20
ARMY_CAMPS = (5, 6)
MAX_AMOUNT = 100_000_000
# The hero's ability is fully charged after 39 s: a longer wait only wastes time.
MAX_HERO_HOLD_S = 45

# Names of the panel's rows, whole as the game writes them (``night_names``).
UPGRADE_NAMES = (
    "star_laboratory",
    "builder_hall",
    "battle_machine",
    "clock_tower",
    "gem_mine",
    "gold_storage",
    "elixir_storage",
    "gold_mine",
    "elixir_collector",
    "healing_hut",
    "archer_tower",
    "double_cannon",
    "cannon",
    "hidden_tesla",
    "firecrackers",
    "crusher",
    "guard_post",
    "air_bombs",
    "roaster",
    "multi_mortar",
    "giant_cannon",
    "ottos_outpost",
)
LAB_NAMES = (
    "night_witch",
    "boxer_giant",
    "bomber",
    "baby_dragon",
    "raged_barbarian",
    "sneaky_archer",
    "cannon_cart",
    "drop_ship",
    "beta_minion",
)
# The troops of the window "Change Troops", in its order.
TROOP_NAMES = (
    "raged_barbarian",
    "sneaky_archer",
    "boxer_giant",
    "beta_minion",
    "bomber",
    "baby_dragon",
    "cannon_cart",
    "night_witch",
    "drop_ship",
    "power_pekka",
    "hog_glider",
    "electrofire_wizard",
)
# The squads of the first stage: ``night.troops`` names all of them or none.
TROOP_SLOTS = 6
MAX_TROOPS_EVERY = 20
# Between the giant with the hero and the witches behind them.
WITCHES_AFTER_S = 1.2
MAX_WITCHES_AFTER_S = 15


@dataclass(frozen=True)
class NightConfig:
    enabled: bool = False
    dry_run: bool = True
    interval_s: int = 14400
    backoff_s: int = 1800
    collect: bool = True
    elixir_cart: bool = True
    clock_tower: bool = True
    upgrade: bool = True
    lab: bool = True
    walls: bool = True
    attack: bool = True
    army_camps: int = 5
    max_battles_per_trip: int = 3
    max_battles_per_day: int = 9
    until_star_bonus: bool = True
    speed_up: bool = True
    ability_spread_s: float = 0.0
    hero_hold_s: float = 0.0
    hero_hold_every: int = 1
    hero_hold_usual_s: float = 0.0
    swap_hero: bool = False
    swap_below: float = 0.5
    ability_by_life: bool = False
    troops: tuple[str, ...] = ()
    troops_usual: tuple[str, ...] = ()
    troops_every: int = 1
    witches_after_s: float = WITCHES_AFTER_S
    witches_every: int = 1
    gold_capacity: int = 0
    elixir_capacity: int = 0
    full_fraction: float = 0.98
    gold_reserve: int = 0
    elixir_reserve: int = 0
    upgrade_order: tuple[str, ...] = UPGRADE_NAMES
    lab_order: tuple[str, ...] = LAB_NAMES

    def full(self, kind: str, amount: int | None) -> bool:
        """The storage of ``kind`` ("gold", "elixir") is known to be full. An unknown
        capacity (0) or an unread counter is no reason to leave a bubble."""
        capacity = {"gold": self.gold_capacity, "elixir": self.elixir_capacity}.get(kind, 0)
        return amount is not None and capacity > 0 and amount >= capacity * self.full_fraction


def _names(section: _Section, key: str, known: tuple[str, ...]) -> tuple[str, ...]:
    names = section.string_list(key)
    for name in names:
        if name not in known:
            raise ConfigError(f"night.{key}: unknown name {name!r} (known: {', '.join(known)})")
    if len(set(names)) != len(names):
        raise ConfigError(f"night.{key}: a name is listed twice")
    return names


def _troops(section: _Section, key: str) -> tuple[str, ...]:
    names = section.string_list(key)
    for name in names:
        if name not in TROOP_NAMES:
            known = ", ".join(TROOP_NAMES)
            raise ConfigError(f"night.{key}: unknown name {name!r} (known: {known})")
    if len(names) not in (0, TROOP_SLOTS):
        raise ConfigError(f"night.{key}: needs {TROOP_SLOTS} names, or none")
    return names


def parse_night(raw: Mapping[str, object]) -> NightConfig:
    """Every key of ``[night]``; a ``ConfigError`` names the one that is wrong."""
    section = _Section("night", raw, NightConfig, Path())
    return NightConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        interval_s=section.integer("interval_s", *INTERVAL_S),
        backoff_s=section.integer("backoff_s", *INTERVAL_S),
        collect=section.boolean("collect"),
        elixir_cart=section.boolean("elixir_cart"),
        clock_tower=section.boolean("clock_tower"),
        upgrade=section.boolean("upgrade"),
        lab=section.boolean("lab"),
        walls=section.boolean("walls"),
        attack=section.boolean("attack"),
        army_camps=section.integer("army_camps", *ARMY_CAMPS),
        max_battles_per_trip=section.integer("max_battles_per_trip", 0, MAX_BATTLES_PER_TRIP),
        max_battles_per_day=section.integer("max_battles_per_day", 0, MAX_BATTLES_PER_DAY),
        until_star_bonus=section.boolean("until_star_bonus"),
        speed_up=section.boolean("speed_up"),
        ability_spread_s=section.number("ability_spread_s", 0, 60),
        hero_hold_s=section.number("hero_hold_s", 0, MAX_HERO_HOLD_S),
        hero_hold_every=section.integer("hero_hold_every", 1, MAX_TROOPS_EVERY),
        hero_hold_usual_s=section.number("hero_hold_usual_s", 0, MAX_HERO_HOLD_S),
        swap_hero=section.boolean("swap_hero"),
        swap_below=section.number("swap_below", 0, 1),
        ability_by_life=section.boolean("ability_by_life"),
        troops=_troops(section, "troops"),
        troops_usual=_troops(section, "troops_usual"),
        troops_every=section.integer("troops_every", 1, MAX_TROOPS_EVERY),
        witches_after_s=section.number("witches_after_s", 0, MAX_WITCHES_AFTER_S),
        witches_every=section.integer("witches_every", 1, MAX_TROOPS_EVERY),
        gold_capacity=section.integer("gold_capacity", 0, MAX_AMOUNT),
        elixir_capacity=section.integer("elixir_capacity", 0, MAX_AMOUNT),
        full_fraction=section.number("full_fraction", 0.5, 1),
        gold_reserve=section.integer("gold_reserve", 0, MAX_AMOUNT),
        elixir_reserve=section.integer("elixir_reserve", 0, MAX_AMOUNT),
        upgrade_order=_names(section, "upgrade_order", UPGRADE_NAMES),
        lab_order=_names(section, "lab_order", LAB_NAMES),
    )


def night_config(path: str | Path | None = None, *, root: Path | None = None) -> NightConfig:
    """``[night]`` of ``config/default.toml`` with the one of ``path`` (else of
    ``config/local.toml`` when present) merged over it."""
    root = root if root is not None else find_root()
    table = _read_toml(root / DEFAULT_FILE).get("night")
    if not isinstance(table, dict):
        raise ConfigError(f"{DEFAULT_FILE}: needs a [night] table")
    override = Path(path) if path is not None else root / "config" / "local.toml"
    if path is not None or override.is_file():
        extra = _read_toml(override).get("night")
        if extra is not None:
            if not isinstance(extra, dict):
                raise ConfigError(f"{override}: night must be a table")
            table = _deep_merge(table, extra)
    return parse_night(table)
