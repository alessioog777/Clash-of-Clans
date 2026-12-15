"""What the bot currently knows about the game."""

from dataclasses import dataclass, field
from enum import StrEnum


class Screen(StrEnum):
    UNKNOWN = "unknown"
    LOADING = "loading"
    VILLAGE = "village"
    ATTACK_SEARCH = "attack_search"
    BATTLE = "battle"
    BATTLE_RESULT = "battle_result"
    DISCONNECTED = "disconnected"
    # A news or offer window over the dimmed village, with a red close button.
    POPUP = "popup"
    # A modal dialog of the game's standard style that is not one of the known dialogs.
    SYSTEM_DIALOG = "system_dialog"


@dataclass(frozen=True)
class Resources:
    """The resource counters of the village; None = not read yet."""

    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None
    gems: int | None = None


@dataclass
class GameState:
    screen: Screen = Screen.UNKNOWN
    screen_score: float = 0.0
    # Filled by a later detection stage; None = not yet detected.
    town_hall_level: int | None = None
    observed_at: float | None = None
    # Time at which the current screen was first seen; None = nothing classified yet.
    screen_since: float | None = None
    # Whether the game was in the foreground at the last check; None = not known.
    foreground: bool | None = None
    total_game_restarts: int = 0
    total_emulator_restarts: int = 0
    # Restarts since the last healthy period (mirrors the watchdog counters).
    consecutive_game_restarts: int = 0
    consecutive_emulator_restarts: int = 0
    last_recovery_at: float | None = None
    resources: Resources = field(default_factory=Resources)
    # Time at which ``resources`` last changed; None = never read.
    resources_at: float | None = None
    last_collect_at: float | None = None
    total_collect_taps: int = 0

    def update_screen(self, screen: Screen, score: float, now: float) -> None:
        """Record the result of a screen classification made at time ``now``."""
        screen = Screen(screen)
        if self.screen_since is None or screen is not self.screen:
            self.screen_since = float(now)
        self.screen = screen
        self.screen_score = float(score)
        self.observed_at = float(now)

    def screen_age(self, now: float) -> float:
        """Seconds for which the current screen has been shown without a change."""
        if self.screen_since is None:
            return 0.0
        return max(0.0, float(now) - self.screen_since)
