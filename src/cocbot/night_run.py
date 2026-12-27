"""The night village in ``cocbot run --night`` (``[night] enabled``).

``NightRoutine.wrap(village)`` goes around every other village handler: only a tick in which
nothing else sent an input is free for a trip, so whatever is due at home goes first, also a
home attack. A trip starts when the village has settled and ``interval_s`` since the last
one (``logs/night.json``, kept across runs) or, after a trip that did not end well,
``backoff_s`` is over. It ends in the home village and with it the tick. A trip that ended in
one of ``night_result.STOPS`` stops this routine for the run, never the rest of the bot.
``--night-farm`` and ``--once`` make the trips at other times (``night_pace``).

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
from cocbot.errors import BotError, ConfigError, InputError, SessionLocked, WindowMinimized
from cocbot.items_cli import dump_saver
from cocbot.night_attack import NightAttacker
from cocbot.night_config import NightConfig, night_config
from cocbot.night_flow import Part, configured_parts, make_flow_factory
from cocbot.night_pace import FINE, Halt, HomeFarm, NightFarm, NightOnce
from cocbot.night_result import STOPS, NightResult
from cocbot.night_state import NightLog, night_log
from cocbot.night_tap import DryStop, NightError
from cocbot.obstacles_run import InputCounter
from cocbot.ranked_cli import check_ranked
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.night")

VillageWrap = Callable[[Handler], Handler]
# Ways home in a row that did not end there; then the watchdog restarts the game.
MAX_RETURNS = 3
# The pause before the next of them: what was in the way may be gone by then.
RETURN_PAUSE_S = 15.0
# The limit of the day for ``--night-farm`` and ``--once``: never met, but below the number that
# stands for a night.json that cannot be read (``night_state.UNREADABLE``).
ASKED_BATTLES = 10_000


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
        pace: NightFarm | NightOnce | None = None,
    ) -> None:
        self._cfg = cfg
        # None: a trip every ``interval_s``.
        self.pace = pace
        # The pause after a trip is counted from the first tick after it.
        self._rest_s: float | None = None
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
        if self._rest_s is not None:
            self.next_at, self._rest_s = ctx.now + self._rest_s, None
        if self.next_at is None and self.pace is not None:
            self.next_at = ctx.now  # the user asked for battles: now
        if self.next_at is None:
            # The first look of this run: the last trip may have been in an earlier one.
            left = self._memory.last_trip + self._cfg.interval_s - self._wall()
            self.next_at = ctx.now + max(0.0, left)
        if ctx.now < self.next_at:
            return "interval"
        if self._stop_wanted():
            return "stop_wanted"
        return None if self.pace is None else self.pace.not_yet(ctx)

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
        parts, battles = configured_parts(self._cfg), self._cfg.max_battles_per_trip
        if self.pace is not None:
            parts, battles = self.pace.trip(ctx)
        result: NightResult | None = None
        try:
            result = self._flow(ctx.device).run(parts, battles)
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("night_interrupted"))
            raise
        except BotError as exc:
            log.warning(format_event("night_failed", why=" ".join(str(exc).split())))
            raise
        finally:
            if self.pace is not None:
                self._rest_s = self.pace.after(result)
        self.results.append(result)
        if result.status in STOPS:
            self.stopped = f"{result.status.value}: {result.reason or '-'}"
            log.warning(
                format_event("night_stopped") + f" - {self.stopped}; no more trips in this run"
            )
        elif self.pace is not None:
            log.info(format_event("night_rest", status=result.status.value, wait_s=self._rest_s))
        elif result.status in FINE:
            self.next_at = ctx.now + self._cfg.interval_s
        else:
            wait = {"status": result.status.value, "wait_s": self._cfg.backoff_s}
            log.info(format_event("night_backoff", **wait))


class NightReturn:
    """The handler of every screen of the night village: home, or nothing at all. It never
    ends a battle: the way home waits inside the tick until the battle is over. After
    ``MAX_RETURNS`` ways that failed it waits for the game to be restarted by the watchdog."""

    def __init__(self, flow: FlowFactory) -> None:
        self._flow = flow
        self.failed = 0
        self._restarts = 0
        # The pause runs from the first tick after a way that failed: a way takes long itself.
        self._resting = False
        self._next_at: float | None = None

    def handlers(self) -> dict[Screen, Handler]:
        return dict.fromkeys(NIGHT_SCREENS, self.handle)

    def _not_now(self, ctx: TickContext) -> bool:
        restarts = ctx.state.total_game_restarts + ctx.state.total_emulator_restarts
        if restarts != self._restarts:
            self._restarts, self.failed, self._resting = restarts, 0, False
        if self.failed >= MAX_RETURNS:
            return True
        if self._resting and self._next_at is None:
            self._next_at = ctx.now + RETURN_PAUSE_S
        return self._resting and ctx.now < (self._next_at or 0.0)

    def handle(self, ctx: TickContext) -> None:
        if self._not_now(ctx):
            return
        self._resting, self._next_at = False, None
        log.info(format_event("night_return", screen=ctx.classification.screen.value))
        why = ""
        try:
            home = self._flow(ctx.device).tidy()
        except DryStop as stop:
            home, why = False, f"dry run, the first input: {stop}"
        except NightError as exc:
            home, why = False, str(exc)
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            self._fail(" ".join(str(exc).split()))
            raise
        if home:
            self.failed = 0
        else:
            self._fail(why)

    def _fail(self, why: str) -> None:
        self.failed += 1
        self._resting = True
        log.warning(
            format_event("night_return_failed", number=self.failed, limit=MAX_RETURNS)
            + (f" - {why}" if why else "")
        )
        if self.failed >= MAX_RETURNS:
            log.warning(
                format_event("night_return_off")
                + " - the game stays in the night village: please take the boat home yourself"
            )


def add_run_flag(run: argparse.ArgumentParser) -> None:
    run.add_argument(
        "--night", action="store_true", help="also visit the night village ([night] enabled)"
    )
    run.add_argument(
        "--night-farm",
        action="store_true",
        help="with --night: one trip with battles after the other; "
        "with --attack in the breaks between the attacks at home",
    )
    run.add_argument(
        "--once",
        action="store_true",
        help="with --attack, --night or --ranked: exactly one attack there, then the run ends",
    )


def check_play(args: argparse.Namespace) -> None:
    """The switches that need another one."""
    if args.night_farm and not args.night:
        raise InputError("run --night-farm needs --night")
    check_ranked(args)
    if args.walls_only and (not args.upgrade or args.once or args.ranked):
        raise InputError("run --walls-only needs --upgrade, without --once or --ranked")
    if args.once and not args.ranked and (args.attack == args.night or args.night_farm):
        raise InputError("run --once needs --attack, --night or --ranked, only one of them")


def night_for_run(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    stop_wanted: Callable[[], bool],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    home: Callable[[], HomeFarm | None] = lambda: None,
) -> tuple[NightRoutine, NightReturn] | None:
    """For ``cocbot run``: None without ``--night``. Files are loaded before the run. ``home``
    gives the farm at home, which is only built later."""
    if not args.night:
        return None
    cfg = night_config(args.config)
    if not cfg.enabled:
        raise ConfigError("run --night: [night] enabled is false")
    log.info(format_event("night_on", dry_run=cfg.dry_run))
    memory = night_log(config.logging.dir)
    pace: NightFarm | NightOnce | None = None
    halt = Halt(stop_wanted)
    # Battles were asked for: neither the star bonus nor the day's limit is where they end. A
    # limit of 0 still forbids them, and so does a night.json that cannot be read.
    asked = replace(
        cfg, until_star_bonus=False, max_battles_per_day=cfg.max_battles_per_day and ASKED_BATTLES
    )
    if args.once:
        cfg = asked
        pace = NightOnce(cfg, memory, halt)
    elif args.night_farm and cfg.attack and cfg.max_battles_per_trip > 0:
        cfg = asked
        pace = NightFarm(cfg, home, halt)
    elif args.night_farm:
        # The settings forbid battles: then the trips come every ``interval_s``, as without it.
        log.warning(format_event("night_farm_off") + " - [night] allows no battles on a trip")
    factory = make_flow_factory(
        config,
        cfg,
        classifier,
        memory,
        save=dump_saver(config.capture.dir),
        battles=lambda hand: NightAttacker(hand, stop_wanted=halt),
        sleep=sleep,
        clock=clock,
    )
    routine = NightRoutine(
        cfg, factory, memory, settle_s=config.village.settle_s, stop_wanted=stop_wanted, pace=pace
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
