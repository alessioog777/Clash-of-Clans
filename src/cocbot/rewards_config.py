"""The ``[rewards]`` section of the configuration: collecting what is free and waiting.

Kept out of ``config.py`` (which is near its size limit); ``config.parse_config`` calls
``parse_rewards`` with its validating section reader. Off and dry by default. What is never
tapped (prices, the golden row, the shop, other tabs) is code, not configuration.
"""

from dataclasses import dataclass
from typing import Protocol

DAY_S = 86400
MAX_PER_DAY = 200


class SectionReader(Protocol):
    """What ``parse_rewards`` needs of ``config._Section``."""

    def boolean(self, key: str) -> bool: ...

    def integer(self, key: str, low: int, high: int | None = None) -> int: ...

    def number(self, key: str, low: float, high: float, *, low_open: bool = False) -> float: ...


@dataclass(frozen=True)
class RewardsConfig:
    # `cocbot run` collects only when this is true.
    enabled: bool
    # Open and read everything, claim nothing.
    dry_run: bool
    # The three sources.
    loot_cart: bool
    season_pass: bool
    achievements: bool
    # At least this long between two calls, and after one that did not end well.
    interval_s: int
    backoff_s: int
    # Claims (a card, an achievement, a cart) per call and in any 24 hours.
    max_per_call: int
    max_per_day: int
    # The cart is emptied when gold or elixir is at most this share of its capacity.
    cart_max_share: float


def parse_rewards(section: SectionReader) -> RewardsConfig:
    return RewardsConfig(
        enabled=section.boolean("enabled"),
        dry_run=section.boolean("dry_run"),
        loot_cart=section.boolean("loot_cart"),
        season_pass=section.boolean("season_pass"),
        achievements=section.boolean("achievements"),
        interval_s=section.integer("interval_s", 300, 7 * DAY_S),
        backoff_s=section.integer("backoff_s", 300, 7 * DAY_S),
        max_per_call=section.integer("max_per_call", 1, 30),
        max_per_day=section.integer("max_per_day", 1, MAX_PER_DAY),
        cart_max_share=section.number("cart_max_share", 0, 1),
    )
