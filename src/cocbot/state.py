"""What the bot currently knows about the game."""

from dataclasses import dataclass
from enum import StrEnum


class Screen(StrEnum):
    UNKNOWN = "unknown"
    LOADING = "loading"
    VILLAGE = "village"
    ATTACK_SEARCH = "attack_search"
    BATTLE = "battle"
    BATTLE_RESULT = "battle_result"
    DISCONNECTED = "disconnected"


@dataclass
class GameState:
    screen: Screen = Screen.UNKNOWN
    screen_score: float = 0.0
    # Filled by a later detection stage; None = not yet detected.
    town_hall_level: int | None = None
    observed_at: float | None = None

    def update_screen(self, screen: Screen, score: float, now: float) -> None:
        """Record the result of a screen classification made at time ``now``."""
        self.screen = Screen(screen)
        self.screen_score = float(score)
        self.observed_at = float(now)
