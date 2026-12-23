"""The night village in ``cocbot run --night`` (``[night] enabled``).

``NightRoutine.wrap(village)`` goes around every other village handler: only a tick in which
nothing else sent an input is free for a trip, so whatever is due at home goes first, also a
home attack. A trip starts when the village has settled and ``interval_s`` since the last
one (``logs/night.json``, kept across runs) or, after a trip that did not end well,
``backoff_s`` is over. It ends in the home village and with it the tick. A trip that ended in
one of ``night_result.STOPS`` stops this routine for the run, never the rest of the bot.

``NightReturn`` is for a game that stands in the night village between two trips (one that
was cut off by a locked session, or the user's own): it takes the boat home.
"""

import argparse
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Protocol

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, ConfigError, SessionLocked, WindowMinimized
from cocbot.items_cli import dump_saver
from cocbot.night_attack import NightAttacker
from cocbot.night_config import NightConfig, night_config
from cocbot.night_flow import Part, configured_parts, make_flow_factory
from cocbot.night_result import STOPS, NightResult, NightStatus
from cocbot.night_state import NightLog, night_log
from cocbot.night_tap import DryStop, NightError
from cocbot.obstacles_run import InputCounter
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.night")

VillageWrap = Callable[[Handler], Handler]
# After one of these the next trip waits the whole interval.
FINE = frozenset({NightStatus.DONE, NightStatus.NOTHING, NightStatus.DRY})
# Ways home in a row that did not end there; then the watchdog restarts the game.
MAX_RETURNS = 3


class Flow(Protocol):
    """What this module needs of ``NightFlow``."""

    def run(self, parts: frozenset[Part], battles: int) -> NightResult: ...

    def tidy(self) -> bool: ...


FlowFactory = Callable[[Device], Flow]


class NightRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: NightConfig,
        flow: FlowFactory,
        memory: NightLog,
        *,
        settle_s: float,
        stop_wanted: Callable[[], bool] = lambda: False,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._cfg = cfg
        self._flow = flow
        self._memory = memory
        self._settle_s = settle_s
        self._stop_wanted = stop_wanted
        self._wall = wall
        self.next_at: float | None = None
        self.stopped: str | None = None
        self.results: list[NightResult] = []
        self._waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            counter = InputCounter(ctx.device)
            village(replace(ctx, device=counter))
            self.handle(ctx, tick_used=counter.sent > 0)

        return handle

    def not_now(self, ctx: TickContext, tick_used: bool) -> str | None:
        """Why no trip starts in this tick; None when one is due."""
        if self.stopped is not None:
            return "stopped"
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if tick_used or ctx.state.last_collect_at == ctx.now:
            return "tick_used"
        if self.next_at is None:
            # The first look of this run: the last trip may have been in an earlier one.
            left = self._memory.last_trip + self._cfg.interval_s - self._wall()
            self.next_at = ctx.now + max(0.0, left)
        if ctx.now < self.next_at:
            return "interval"
        if self._stop_wanted():
            return "stop_wanted"
        return None

    def handle(self, ctx: TickContext, *, tick_used: bool) -> None:
        why = self.not_now(ctx, tick_used)
        if why is None:
            self._waiting = None
            self._trip(ctx)
        elif why != self._waiting and why != "tick_used":
            log.info(format_event("night_wait", why=why))
            self._waiting = why

    def _trip(self, ctx: TickContext) -> None:
        log.info(format_event("night_call", number=len(self.results) + 1))
        # Before the trip: an error out of it waits like a trip that did not end well.
        self.next_at = ctx.now + self._cfg.backoff_s
        try:
            result = self._flow(ctx.device).run(
                configured_parts(self._cfg), self._cfg.max_battles_per_trip
            )
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("night_interrupted"))
            raise
        except BotError as exc:
            log.warning(format_event("night_failed", why=" ".join(str(exc).split())))
            raise
        self.results.append(result)
        if result.status in STOPS:
            self.stopped = f"{result.status.value}: {result.reason or '-'}"
            log.warning(
                format_event("night_stopped") + f" - {self.stopped}; no more trips in this run"
            )
        elif result.status in FINE:
            self.next_at = ctx.now + self._cfg.interval_s
        else:
            wait = {"status": result.status.value, "wait_s": self._cfg.backoff_s}
            log.info(format_event("night_backoff", **wait))


class NightReturn:
    """The handler of every screen of the night village: home, or nothing at all. It never
    ends a battle: the way home waits inside the tick until the battle is over."""

    def __init__(self, flow: FlowFactory) -> None:
        self._flow = flow
        self.failed = 0

    def handlers(self) -> dict[Screen, Handler]:
        return dict.fromkeys(NIGHT_SCREENS, self.handle)

    def handle(self, ctx: TickContext) -> None:
        if self.failed >= MAX_RETURNS:
            return
        log.info(format_event("night_return", screen=ctx.classification.screen.value))
        why = ""
        try:
            home = self._flow(ctx.device).tidy()
        except DryStop as stop:
            home, why = False, f"dry run, the first input: {stop}"
        except NightError as exc:
            home, why = False, str(exc)
        if home:
            self.failed = 0
            return
        self.failed += 1
        log.warning(
            format_event("night_return_failed", number=self.failed, limit=MAX_RETURNS)
            + (f" - {why}" if why else "")
        )


def add_run_flag(run: argparse.ArgumentParser) -> None:
    run.add_argument(
        "--night", action="store_true", help="also visit the night village ([night] enabled)"
    )


def night_for_run(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    stop_wanted: Callable[[], bool],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> tuple[NightRoutine, NightReturn] | None:
    """For ``cocbot run``: None without ``--night``. Files are loaded before the run."""
    if not args.night:
        return None
    cfg = night_config(args.config)
    if not cfg.enabled:
        raise ConfigError("run --night: [night] enabled is false")
    log.info(format_event("night_on", dry_run=cfg.dry_run))
    memory = night_log(config.logging.dir)
    factory = make_flow_factory(
        config,
        cfg,
        classifier,
        memory,
        save=dump_saver(config.capture.dir),
        battles=lambda hand: NightAttacker(hand, stop_wanted=stop_wanted),
        sleep=sleep,
        clock=clock,
    )
    routine = NightRoutine(
        cfg, factory, memory, settle_s=config.village.settle_s, stop_wanted=stop_wanted
    )
    return routine, NightReturn(factory)


def night_village_wrap(
    night: tuple[NightRoutine, NightReturn] | None,
    farm: VillageWrap | None,
    extra: dict[str, object],
) -> VillageWrap | None:
    """The village wrapper with the night trips outside everything in it (``farm``), and
    the way home among ``extra["closers"]``; ``farm`` itself without ``--night``."""
    if night is None:
        return farm
    routine, way_home = night
    found = extra.get("closers")
    extra["closers"] = {**(found if isinstance(found, Mapping) else {}), **way_home.handlers()}
    if farm is None:
        return routine.wrap
    return lambda village: routine.wrap(farm(village))
