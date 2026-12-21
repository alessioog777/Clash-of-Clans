"""The ``[research]`` table: lab research chosen from the lab tab of the builder menu.

It lives in ``config/research.toml``; a ``[research]`` table in the override file
(``config/local.toml``, or the ``--config`` file) is merged over it key by key.

Off by default and safe by default: ``enabled = false``; ``dry_run = true`` runs the call
up to the tap on the chosen row, saves the screen that tap opens and goes home without
paying (no frame of that screen exists yet: nothing can be verified on it, so nothing is
ever paid there before it was captured and a check for it was built).
"""

from dataclasses import dataclass
from pathlib import Path

from cocbot.config import _deep_merge, _read_toml, _Section
from cocbot.errors import ConfigError
from cocbot.research_names import RESEARCH_NAMES

MAX_RESERVE = 50_000_000
INTERVAL_S = (300, 7 * 86400)
MAX_PER_RUN = 20
RESEARCH_FILE = Path("config") / "research.toml"


@dataclass(frozen=True)
class ResearchConfig:
    enabled: bool
    # Tap the chosen row, save the screen it opens, go home: never a confirm.
    dry_run: bool
    # Unit ids (``research_names.RESEARCH_NAMES``), the first one offered wins.
    priority: tuple[str, ...]
    # After the priority: a row of "Suggested upgrades" (its first one offered).
    suggested: bool
    # A research is paid only from a storage at least this full (of its farm capacity).
    min_fill: float
    # At least this long between two calls, in seconds.
    interval_s: int
    # After a call that found the lab busy or nothing to research: wait this long.
    retry_s: int
    # Calls that tapped a row, per run.
    max_per_run: int
    # Kept in each storage: a price must fit in what is above it.
    reserve_elixir: int
    reserve_dark: int

    def reserve(self, resource: str) -> int:
        return {"elixir": self.reserve_elixir, "dark_elixir": self.reserve_dark}.get(resource, 0)


def parse_research(section: _Section) -> ResearchConfig:
    """Every key of ``[research]``; a ``ConfigError`` names the one that is wrong."""
    priority = section.string_list("priority")
    for name in priority:
        if name not in RESEARCH_NAMES:
            raise ConfigError(f"research.priority: unknown unit {name!r}")
    if len(set(priority)) != len(priority):
        raise ConfigError("research.priority: a unit is named twice")
    cfg = ResearchConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        priority=priority,
        suggested=section.boolean("suggested"),
        min_fill=section.number("min_fill", 0, 1, low_open=True),
        interval_s=section.integer("interval_s", *INTERVAL_S),
        retry_s=section.integer("retry_s", *INTERVAL_S),
        max_per_run=section.integer("max_per_run", 1, MAX_PER_RUN),
        reserve_elixir=section.integer("reserve_elixir", 0, MAX_RESERVE),
        reserve_dark=section.integer("reserve_dark", 0, MAX_RESERVE),
    )
    if not cfg.priority and not cfg.suggested:
        raise ConfigError("research: an empty priority needs suggested = true")
    return cfg


def load_research_config(root: Path, override: Path | None = None) -> ResearchConfig:
    """``config/research.toml`` under ``root`` with the ``[research]`` table of
    ``override`` (else ``config/local.toml`` when present) merged over it."""
    data = _read_toml(root / RESEARCH_FILE)
    table = data.get("research")
    if not isinstance(table, dict):
        raise ConfigError(f"{RESEARCH_FILE}: needs a [research] table")
    path = override if override is not None else root / "config" / "local.toml"
    if override is not None or path.is_file():
        extra = _read_toml(path).get("research")
        if extra is not None:
            if not isinstance(extra, dict):
                raise ConfigError(f"{path}: research must be a table")
            table = _deep_merge(table, extra)
    return parse_research(_Section("research", table, ResearchConfig, root))
