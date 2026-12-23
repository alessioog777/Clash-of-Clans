"""The ``[supervisor]`` table of ``config/default.toml``."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SupervisorConfig:
    tick_interval_s: float
    tap_cooldown_s: float
    lock_poll_s: float


def parse_supervisor(section) -> SupervisorConfig:  # section: config._Section
    return SupervisorConfig(
        tick_interval_s=section.number("tick_interval_s", 0, 60, low_open=True),
        tap_cooldown_s=section.number("tap_cooldown_s", 0, 600, low_open=True),
        lock_poll_s=section.number("lock_poll_s", 0, 600, low_open=True),
    )
