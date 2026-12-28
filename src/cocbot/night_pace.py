"""When the trips of ``cocbot run --night`` start if the user asked for battles there.

``NightFarm`` (``--night-farm``): one trip after the other. ``NightOnce`` (``--once``): one trip
with exactly one battle. Without either the trips come every ``interval_s`` (``night_run``).

The farm at home and the one in the night village share one game, so they take turns. Neither
ever cuts off the other: both decide only on the plain home village, between two routines, and
a trip ends there again.
"""

import logging
from collections.abc import Callable
from typing import Protocol

from cocbot.night_config import NightConfig
from cocbot.night_flow import Part, configured_parts
from cocbot.night_result import STOPS, NightResult, NightStatus
from cocbot.night_state import NightLog
from cocbot.state import Resources
from cocbot.supervisor import TickContext, format_event

log = logging.getLogger("cocbot.night")

# After one of these there is no use in trying again at once.
FINE = frozenset({NightStatus.DONE, NightStatus.NOTHING, NightStatus.DRY})

# Measured over 7 trips with battles on 24.12.: the boat, collecting and upgrades took 125 to
# 200 s in all, a battle 70 to 155 s, a trip with three of them 6 to 11 minutes.
AROUND_S = 180.0
BATTLE_S = 150.0
# Between two trips the home village has so long for collecting, builders and laboratory.
HOME_S = 60.0
# When the attacks at home come without a break, a trip follows after so many of them. They
# take about as long (2 to 4 minutes each) as the usual trip with three battles.
ATTACKS_PER_TRIP = 3
# With full storages there: a builder or the laboratory that gets free waits no longer.
FULL_S = 3600.0
# After so many battles in a row with less than a star each the next trip waits ``interval_s``.
MAX_LOST = 2
# ``NightOnce``: trips until one brings a battle, and the pause between two.
ONCE_TRIES = 3
ONCE_WAIT_S = 60.0


class HomeFarm(Protocol):
    """What this module needs of ``farm.Farm``."""

    started: list[float]

    def free_s(self, now: float, resources: Resources) -> float: ...


class Halt:
    """What the battles of a trip ask before each one: has the user asked for a pause or a stop?
    A yes is kept until the next trip: "Carry on", "Keep running" or Back in the clan war may
    have taken the request back before the trip is home again."""

    def __init__(self, wanted: Callable[[], bool] = lambda: False) -> None:
        self._wanted = wanted
        self.met = False

    def __call__(self) -> bool:
        wanted = self._wanted()
        self.met = self.met or wanted
        return wanted


class NightFarm:
    """One instance lives for the whole run.

    With a farm at home the rule is: an attack that is due at home goes first, and the boat
    uses the breaks. A trip starts when no attack is due at home for at least a trip with one
    battle, with as many battles as fit into the break. The way there costs about three minutes
    however many battles follow, so a shorter break is not worth it. Where the attacks at home
    leave no such break (``min_interval_s`` of a few seconds), the two take turns:
    ``ATTACKS_PER_TRIP`` attacks at home, then one whole trip. A home whose storages cannot be
    read attacks nothing either and lets the boat go (``Farm.free_s``). So neither waits for ever.
    Once the storages over there are full the boat comes only every ``FULL_S``.
    """

    def __init__(
        self,
        cfg: NightConfig,
        home: Callable[[], HomeFarm | None] = lambda: None,
        halt: Halt | None = None,
    ) -> None:
        self._cfg = cfg
        self._home = home
        self._halt = halt or Halt()
        # Attacks at home when the last trip began, and the one before it.
        self._attacks = self._attacks_before = 0
        self._lost = 0

    def _fit(self, ctx: TickContext) -> int:
        """How many battles a trip may have now; 0: home goes first."""
        most = self._cfg.max_battles_per_trip  # at least 1, else there is no ``NightFarm``
        home = self._home()
        if home is None or len(home.started) - self._attacks >= ATTACKS_PER_TRIP:
            return most
        free = home.free_s(ctx.now, ctx.state.resources)
        return int(min(most, max(0.0, free - AROUND_S) // BATTLE_S))

    def not_yet(self, ctx: TickContext) -> str | None:
        return None if self._fit(ctx) else "home_first"

    def trip(self, ctx: TickContext) -> tuple[frozenset[Part], int]:
        battles, home = self._fit(ctx), self._home()
        self._halt.met = False
        self._attacks_before = self._attacks
        self._attacks = 0 if home is None else len(home.started)
        return configured_parts(self._cfg) | {Part.BATTLE}, battles

    def after(self, result: NightResult | None) -> float:
        """How long the next trip waits. After one without a battle, or after lost ones, the next
        would end the same way: the limit of the day, or an army that is not ready."""
        if result is None or result.status not in FINE:
            return float(self._cfg.backoff_s)
        if self._halt.met and not result.battles:
            # The user kept the battles back, not the game: this trip does not count.
            self._attacks = self._attacks_before
            return HOME_S
        if result.storages_full and self._home() is not None:
            # More loot has no room there: the time is worth more at home.
            wait_s = min(FULL_S, float(self._cfg.interval_s))
            log.info(format_event("night_storages_full", wait_s=wait_s))
            self._lost = 0
            return wait_s
        self._lost = 0 if result.stars >= result.battles else self._lost + result.battles
        if result.battles and self._lost < MAX_LOST:
            return HOME_S
        self._lost = 0
        return float(self._cfg.interval_s)


class NightOnce:
    """Exactly one battle. It is written to ``logs/night.json`` before the game looks for an
    opponent, so also after an error it is known whether there was one."""

    def __init__(self, cfg: NightConfig, memory: NightLog, halt: Halt | None = None) -> None:
        self._cfg = cfg
        self._memory = memory
        self._halt = halt or Halt()
        self._before = 0
        self._trips = 0
        # How it ended (``control_files.ONCE_ENDS``); "" before that.
        self.ended = ""

    def not_yet(self, ctx: TickContext) -> str | None:
        return "once" if self.ended else None

    def trip(self, ctx: TickContext) -> tuple[frozenset[Part], int]:
        self._trips += 1
        self._halt.met = False
        self._before = self._memory.battles_here
        return frozenset({Part.BATTLE}), 1

    def after(self, result: NightResult | None) -> float:
        if self._memory.battles_here > self._before or (result is not None and result.battles):
            self.ended = "interrupted" if result is None else "done"
        elif self._memory.battles_today() >= self._cfg.max_battles_per_day:
            self.ended = "limit"
        elif self._halt.met and (result is None or result.status not in STOPS):
            self._trips -= 1  # the user kept the battle back: it is still to come
        elif self._trips >= ONCE_TRIES or (
            result is not None and (result.status in STOPS or result.status in FINE)
        ):
            self.ended = "no_battle"
        return ONCE_WAIT_S
