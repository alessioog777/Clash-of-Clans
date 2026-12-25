"""Escalation logic of the supervisor. Pure: no I/O, no sleeping, no logging.

The supervisor reports which symptoms it sees on every tick. A symptom that persists
longer than its threshold triggers the next step of the ladder:
restart the game -> restart the emulator -> give up.

The restart counters are reset after a healthy period: ``healthy_reset_s`` without a
recovery action and without a symptom that lasted a relevant share of its threshold.
A short blip (one static or unrecognised frame) does not end a healthy period.
"""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from cocbot.config import WatchdogConfig


class Symptom(StrEnum):
    DEVICE_LOST = "device_lost"
    NOT_FOREGROUND = "not_foreground"
    NO_FRAME = "no_frame"
    FROZEN = "frozen"
    UNKNOWN_SCREEN = "unknown_screen"
    # A screen that should pass by itself or after one tap (loading, disconnected, popup)
    # stays.
    STUCK_SCREEN = "stuck_screen"


class Action(StrEnum):
    NONE = "none"
    RESTART_GAME = "restart_game"
    RESTART_EMULATOR = "restart_emulator"
    GIVE_UP = "give_up"


@dataclass(frozen=True)
class Decision:
    action: Action
    symptom: Symptom | None = None
    duration_s: float = 0.0
    # Consecutive counters after this decision.
    game_restarts: int = 0
    emulator_restarts: int = 0
    counters_reset: bool = False


# First expired symptom in this order wins.
_PRIORITY = (
    Symptom.DEVICE_LOST,
    Symptom.NOT_FOREGROUND,
    Symptom.NO_FRAME,
    Symptom.FROZEN,
    Symptom.UNKNOWN_SCREEN,
    Symptom.STUCK_SCREEN,
)

# A symptom that lasted this share of its threshold ends the healthy period.
UNHEALTHY_FRACTION = 0.5


class Watchdog:
    def __init__(self, cfg: WatchdogConfig, *, check_unknown: bool = True) -> None:
        self._cfg = cfg
        self._check_unknown = check_unknown
        self._thresholds = {
            Symptom.DEVICE_LOST: cfg.device_lost_s,
            Symptom.NOT_FOREGROUND: cfg.not_foreground_s,
            Symptom.NO_FRAME: cfg.frozen_s,
            Symptom.FROZEN: cfg.frozen_s,
            Symptom.UNKNOWN_SCREEN: cfg.unknown_screen_s,
            Symptom.STUCK_SCREEN: cfg.stuck_screen_s,
        }
        self._since: dict[Symptom, float] = {}
        self._game_restarts = 0
        self._emulator_restarts = 0
        # Both as they were before the last step.
        self._former = (0, 0)
        # Start of the current healthy period; None while the bot is not healthy.
        self._healthy_since: float | None = None

    @property
    def game_restarts(self) -> int:
        return self._game_restarts

    @property
    def emulator_restarts(self) -> int:
        return self._emulator_restarts

    def observe(self, symptoms: Collection[Symptom], now: float) -> Decision:
        """Record the symptoms seen at time ``now`` and decide what to do about them."""
        present = {Symptom(symptom) for symptom in symptoms}
        if not self._check_unknown:
            present.discard(Symptom.UNKNOWN_SCREEN)
        for symptom in Symptom:
            if symptom in present:
                self._since.setdefault(symptom, now)
            else:
                # A symptom has to be continuous to expire.
                self._since.pop(symptom, None)
        for symptom in _PRIORITY:
            if symptom in self._since:
                duration = now - self._since[symptom]
                if duration >= self._thresholds[symptom]:
                    return self.escalate(symptom, now, duration)
        if any(
            now - since >= UNHEALTHY_FRACTION * self._thresholds[symptom]
            for symptom, since in self._since.items()
        ):
            self._healthy_since = None
        elif self._healthy_since is None:
            self._healthy_since = now
        if (
            not self._since
            and (self._game_restarts or self._emulator_restarts)
            and self._healthy_since is not None
            and now - self._healthy_since >= self._cfg.healthy_reset_s
        ):
            self._game_restarts = 0
            self._emulator_restarts = 0
            return Decision(Action.NONE, counters_reset=True)
        return Decision(
            Action.NONE,
            game_restarts=self._game_restarts,
            emulator_restarts=self._emulator_restarts,
        )

    def escalate(self, symptom: Symptom, now: float, duration_s: float = 0.0) -> Decision:
        """Take the next step of the ladder for ``symptom``."""
        symptom = Symptom(symptom)
        self._former = (self._game_restarts, self._emulator_restarts)
        # A lost device cannot be cured by restarting the game: that needs adb itself.
        if symptom is not Symptom.DEVICE_LOST and self._game_restarts < self._cfg.max_game_restarts:
            self._game_restarts += 1
            action = Action.RESTART_GAME
        elif self._emulator_restarts < self._cfg.max_emulator_restarts:
            self._emulator_restarts += 1
            # After an emulator restart the game gets a fresh set of restarts.
            self._game_restarts = 0
            action = Action.RESTART_EMULATOR
        else:
            action = Action.GIVE_UP
        self._since.clear()
        self._healthy_since = now
        return Decision(
            action,
            symptom=symptom,
            duration_s=duration_s,
            game_restarts=self._game_restarts,
            emulator_restarts=self._emulator_restarts,
        )

    def take_back(self, now: float) -> None:
        """The last step was not carried out: it does not count, and the symptom has to last
        as long again."""
        self._game_restarts, self._emulator_restarts = self._former
        self.settle(now)

    def settle(self, now: float) -> None:
        """Start a fresh observation period, e.g. after a recovery action has finished.

        The time the action took counts neither towards a symptom nor as healthy time.
        """
        self._since.clear()
        self._healthy_since = now
