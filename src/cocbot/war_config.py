"""The ``[war]`` table of ``config/default.toml``: whether the base picked in the panel may be
attacked at all.

A ``[war]`` table in the override file (``config/local.toml``, or the ``--config`` file) is
merged over it. Off by default, and never enough alone: ``cocbot war`` needs ``--attack`` too, which
says what the user has confirmed. The weaker of the two counts.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cocbot.config import _deep_merge, _read_toml, _Section, find_root
from cocbot.errors import ConfigError

DEFAULT_FILE = Path("config") / "default.toml"


class WarAttack(StrEnum):
    OFF = "off"
    # Everything up to the tap on "Attack!", which is only logged.
    DRY = "dry"
    ON = "on"

    def at_most(self, other: "WarAttack") -> "WarAttack":
        """The one of the two that does less."""
        order = list(WarAttack)
        return min(self, other, key=order.index)


@dataclass(frozen=True)
class WarConfig:
    attack: WarAttack
    # Whether a Hero Potion and a Power Potion are taken right before a real attack.
    potions: bool


def parse_war(raw: Mapping[str, object]) -> WarConfig:
    section = _Section("war", raw, WarConfig, Path())
    said = section.string("attack")
    if said not in list(WarAttack):
        raise ConfigError(f"war.attack: must be one of {', '.join(WarAttack)}, got {said!r}")
    return WarConfig(WarAttack(said), section.boolean("potions"))


def war_config(path: str | Path | None = None, *, root: Path | None = None) -> WarConfig:
    """``[war]`` of the defaults with the one of ``path`` (else of ``config/local.toml`` when
    present) merged over it."""
    root = root if root is not None else find_root()
    table = _read_toml(root / DEFAULT_FILE).get("war")
    if not isinstance(table, dict):
        raise ConfigError(f"{DEFAULT_FILE}: needs a [war] table")
    override = Path(path) if path is not None else root / "config" / "local.toml"
    if path is not None or override.is_file():
        extra = _read_toml(override).get("war")
        if extra is not None:
            if not isinstance(extra, dict):
                raise ConfigError(f"{override}: war must be a table")
            table = _deep_merge(table, extra)
    return parse_war(table)
