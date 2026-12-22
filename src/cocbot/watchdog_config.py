"""The ``[watchdog]`` section of the configuration: when the game is restarted.

Kept out of ``config.py`` (which is near its size limit); ``config.parse_config`` calls
``parse_watchdog`` with its validating section reader.
"""

from dataclasses import dataclass

from cocbot.farm_config import SectionReader


@dataclass(frozen=True)
class WatchdogConfig:
    unknown_screen_s: float
    frozen_s: float
    not_foreground_s: float
    device_lost_s: float
    max_game_restarts: int
    max_emulator_restarts: int
    healthy_reset_s: float
    stuck_screen_s: float
    # A tapped dialog (the reload of "disconnected", the button of a popup) that is still
    # there after this many taps, the first at least ``dialog_restart_s`` ago, gets the
    # game closed and started again (``dialog_restart``). 0 = never.
    dialog_restart_taps: int
    dialog_restart_s: float
    # At most this many of those restarts per sliding hour; one more stops the run.
    max_dialog_restarts_per_hour: int


def parse_watchdog(section: SectionReader) -> WatchdogConfig:
    def seconds(key: str) -> float:
        return section.number(key, 0, 86400, low_open=True)

    return WatchdogConfig(
        unknown_screen_s=seconds("unknown_screen_s"),
        frozen_s=seconds("frozen_s"),
        not_foreground_s=seconds("not_foreground_s"),
        device_lost_s=seconds("device_lost_s"),
        max_game_restarts=section.integer("max_game_restarts", 0, 20),
        max_emulator_restarts=section.integer("max_emulator_restarts", 0, 10),
        healthy_reset_s=seconds("healthy_reset_s"),
        stuck_screen_s=seconds("stuck_screen_s"),
        dialog_restart_taps=section.integer("dialog_restart_taps", 0, 20),
        dialog_restart_s=section.number("dialog_restart_s", 0, 3600),
        max_dialog_restarts_per_hour=section.integer("max_dialog_restarts_per_hour", 1, 20),
    )
