"""The ``[obstacles]`` table: removing bushes, trunks and trees (``config/obstacles.toml``).

An ``[obstacles]`` table in the override file (``config/local.toml``, or the ``--config``
file) is merged over it key by key. Off and dry by default. What may never be paid (gems,
dark elixir) and never be tapped (the blue "Move") is code, not configuration.
"""

from dataclasses import dataclass
from pathlib import Path

from cocbot.config import _deep_merge, _read_toml, _Section
from cocbot.errors import ConfigError
from cocbot.obstacles_vision import EVENT_KINDS

OBSTACLES_FILE = Path("config") / "obstacles.toml"
INTERVAL_S = (300, 7 * 86400)
MAX_PER_DAY = 100
MAX_RESERVE = 100_000_000
# What the trees of an event cost (2026 Clashmas Tree: gold).
EVENT_TREE_PRICE = 25_000


@dataclass(frozen=True)
class ObstaclesConfig:
    enabled: bool
    dry_run: bool
    max_per_call: int
    max_per_day: int
    max_price: int
    interval_s: int
    backoff_s: int
    min_free_builders: int
    reserve_gold: int
    reserve_elixir: int
    verify_s: int
    # Trees of an event (``obstacles_vision.EVENT_KINDS``) are removed too.
    remove_event_trees: bool = False

    def max_price_of(self, kind: str) -> int:
        """The highest price of one ``kind``: the trees of an event cost more than
        ``max_price`` and are removed only on request, which then covers their price."""
        if self.remove_event_trees and kind in EVENT_KINDS:
            return max(self.max_price, EVENT_TREE_PRICE)
        return self.max_price

    @property
    def reserve(self) -> dict[str, int]:
        return {"gold": self.reserve_gold, "elixir": self.reserve_elixir}


def parse_obstacles(section: _Section) -> ObstaclesConfig:
    """Every key of ``[obstacles]``; a ``ConfigError`` names the one that is wrong."""
    return ObstaclesConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        max_per_call=section.integer("max_per_call", 1, 10),
        max_per_day=section.integer("max_per_day", 1, MAX_PER_DAY),
        max_price=section.integer("max_price", 1, 100_000),
        interval_s=section.integer("interval_s", *INTERVAL_S),
        backoff_s=section.integer("backoff_s", *INTERVAL_S),
        min_free_builders=section.integer("min_free_builders", 1, 6),
        reserve_gold=section.integer("reserve_gold", 0, MAX_RESERVE),
        reserve_elixir=section.integer("reserve_elixir", 0, MAX_RESERVE),
        verify_s=section.integer("verify_s", 5, 600),
        remove_event_trees=section.boolean("remove_event_trees"),
    )


def load_obstacles_config(root: Path, override: Path | None = None) -> ObstaclesConfig:
    """``config/obstacles.toml`` under ``root`` with the ``[obstacles]`` table of
    ``override`` (else ``config/local.toml`` when present) merged over it."""
    table = _read_toml(root / OBSTACLES_FILE).get("obstacles")
    if not isinstance(table, dict):
        raise ConfigError(f"{OBSTACLES_FILE}: needs an [obstacles] table")
    path = override if override is not None else root / "config" / "local.toml"
    if override is not None or path.is_file():
        extra = _read_toml(path).get("obstacles")
        if extra is not None:
            if not isinstance(extra, dict):
                raise ConfigError(f"{path}: obstacles must be a table")
            table = _deep_merge(table, extra)
    return parse_obstacles(_Section("obstacles", table, ObstaclesConfig, root))
