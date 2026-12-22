"""Removing obstacles in ``cocbot run`` (``[obstacles] enabled``).

``ObstacleRoutine.wrap(village)`` is the outermost village handler: everything else of the
tick runs first (chores, upgrades, army, research, items, the attack), on a device that
counts its input (``InputCounter``). Only a tick in which none of them sent anything is
free for an obstacle: nothing that was due is delayed by more than the one call.

A call then starts when the village has settled, ``interval_s`` (after a failed call
``backoff_s``) is over, fewer than ``max_per_day`` obstacles went in the last 24 hours and
the village shows a free builder. A call that ends unproven, stuck or with something left
selected stops this routine for the run, never the farm or the upgrades. One that was cut
off (a locked session, a popup) with a bar perhaps left open is tidied up on the next
village tick before anything else runs: a selection stops the wall upgrades for the run.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.farm_config import STORAGE_NAMES
from cocbot.geometry import Frame, Point
from cocbot.obstacles_config import ObstaclesConfig
from cocbot.obstacles_flow import ObstacleFlow
from cocbot.obstacles_look import Village, read_builder_strip
from cocbot.obstacles_pay import Saver
from cocbot.obstacles_result import FINE, STOPS, ObstacleResult, ObstacleStatus
from cocbot.obstacles_state import ObstacleLog, obstacle_log
from cocbot.obstacles_tap import DryStop, ObstacleError
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade_run import UpgradeFiles, load_upgrade_files
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.village import read_resources
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.obstacles")

# A call that sent nothing (a counter behind a snowflake) is tried again after this.
RETRY_S = 300.0
# Village ticks on which a bar left open is taken away before the routine gives up.
MAX_TIDY_TICKS = 5


class Flow(Protocol):
    """What the routine needs of ``ObstacleFlow``."""

    selected: bool

    @property
    def taps(self) -> tuple[str, ...]: ...

    def run(self, limit: int) -> ObstacleResult: ...

    def tidy(self) -> bool: ...


FlowFactory = Callable[[Device], Flow]


class InputCounter:
    """``Device`` that passes everything on and counts taps, swipes and wheel turns."""

    def __init__(self, inner: Device) -> None:
        self._inner = inner
        self.size = inner.size
        self.sent = 0

    def __getattr__(self, name: str) -> object:
        # ``dry_run``, ``session_locked`` and other extras of the device stay reachable.
        return getattr(self._inner, name)

    def screenshot(self) -> Frame:
        return self._inner.screenshot()

    def tap(self, point: Point) -> None:
        self.sent += 1
        self._inner.tap(point)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.sent += 1
        self._inner.swipe(start, end, duration_ms)

    def wheel(self, point: Point, notches: int) -> None:
        self.sent += 1
        self._inner.wheel(point, notches)


class ObstacleRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: ObstaclesConfig,
        flow: FlowFactory,
        memory: ObstacleLog,
        *,
        settle_s: float,
        read_builders: Callable[[Frame], tuple[int, int] | None] = read_builder_strip,
    ) -> None:
        self._cfg = cfg
        self._flow = flow
        self._memory = memory
        self._settle_s = settle_s
        self._read_builders = read_builders
        self.next_at: float | None = None
        self.stopped: str | None = None
        self.calls = 0
        self.results: list[ObstacleResult] = []
        # A call was cut off and may have left a bar open.
        self.untidy = False
        self._tidy_tries = 0
        self._waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            if self.untidy and not self._tidied(ctx):
                return
            counter = InputCounter(ctx.device)
            village(replace(ctx, device=counter))
            self.handle(ctx, tick_used=counter.sent > 0)

        return handle

    def not_now(self, ctx: TickContext, tick_used: bool) -> str | None:
        """Why no call starts in this tick; None when one is due."""
        if self.stopped is not None:
            return "stopped"
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if tick_used or ctx.state.last_collect_at == ctx.now:
            return "tick_used"
        if self.next_at is not None and ctx.now < self.next_at:
            return "interval"
        if self._memory.removed_today() >= self._cfg.max_per_day:
            return "day_limit"
        builders = self._read_builders(ctx.frame)
        if builders is None or builders[0] < self._cfg.min_free_builders:
            return "no_free_builder"
        return None

    def handle(self, ctx: TickContext, *, tick_used: bool) -> None:
        why = self.not_now(ctx, tick_used)
        if why is not None:
            # "tick_used" comes and goes with every collect tap: not worth a line.
            if why != self._waiting and why != "tick_used":
                log.info(format_event("obstacles_wait", why=why))
                self._waiting = why
            return
        self._waiting = None
        self._call(ctx)

    def _call(self, ctx: TickContext) -> None:
        self.calls += 1
        left = self._cfg.max_per_day - self._memory.removed_today()
        log.info(format_event("obstacles_call", number=self.calls, day_left=left))
        # Before the call: an error out of it waits like a failed call.
        self.next_at = ctx.now + self._cfg.backoff_s
        flow = self._flow(ctx.device)
        try:
            result = flow.run(self._cfg.max_per_call)
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("obstacles_interrupted"))
            raise
        except (ObstacleError, DryStop) as exc:
            self._stop(f"a tap was refused: {' '.join(str(exc).split())}")
            return
        except BotError as exc:
            log.warning(format_event("obstacles_failed", why=" ".join(str(exc).split())))
            raise
        finally:
            self.untidy = flow.selected
            if "remove" in flow.taps:
                # Something was paid (or may have been): the counters are stale.
                stale = dict.fromkeys(STORAGE_NAMES, None)
                ctx.state.resources = replace(ctx.state.resources, **stale)
                ctx.state.resources_at = ctx.now
        self.results.append(result)
        if result.status in STOPS:
            self._stop(f"{result.status.value}: {result.reason or '-'}")
        elif result.status in FINE:
            self.next_at = ctx.now + self._cfg.interval_s
        elif result.status is ObstacleStatus.NOT_READY and not result.taps:
            self.next_at = ctx.now + RETRY_S
        else:
            log.info(
                format_event(
                    "obstacles_backoff", status=result.status.value, wait_s=self._cfg.backoff_s
                )
            )

    def _tidied(self, ctx: TickContext) -> bool:
        """Take away what a cut-off call left selected; whether the tick may go on. A
        popup in the way passes, so this is tried on up to ``MAX_TIDY_TICKS`` village
        ticks; a selection that stays then is reported and left to the others' checks."""
        if ctx.classification.screen is not Screen.VILLAGE:
            return True
        flow = self._flow(ctx.device)
        self._tidy_tries += 1
        last = self._tidy_tries >= MAX_TIDY_TICKS
        try:
            clean = flow.tidy()
        except (ObstacleError, DryStop) as exc:
            clean, last = False, True
            log.warning(format_event("obstacles_failed", why=" ".join(str(exc).split())))
        log.info(format_event("obstacles_tidied", clean=clean, taps=len(flow.taps)))
        if clean or last:
            self.untidy, self._tidy_tries = False, 0
        if last and not clean:
            self._stop("a selection of a cut-off call stayed")
        # A tick that sent a tap, or saw something else than the plain village, is over:
        # the next one classifies a fresh frame.
        return clean and not flow.taps

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(
            format_event("obstacles_stopped")
            + f" - {why}; no more obstacles are removed in this run"
        )


def make_flow_factory(
    config: Config,
    classifier: ScreenClassifier,
    cfg: ObstaclesConfig,
    files: UpgradeFiles,
    memory: ObstacleLog,
    *,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[Device], ObstacleFlow]:
    collect, counters = files.village.collect, files.village.counters

    def factory(device: Device) -> ObstacleFlow:
        tapper = UpgradeTapper(device, classifier, files.layout, collect, clock, cost_cap=0)
        village = Village(
            tapper,
            lambda frame: read_resources(frame, counters),
            min_free=cfg.min_free_builders,
        )
        return ObstacleFlow(
            device,
            village,
            collect,
            cfg,
            memory,
            save=save,
            sleep=sleep,
            clock=clock,
            after_tap_s=config.upgrade.after_tap_s,
        )

    return factory


def make_obstacles(
    config: Config,
    classifier: ScreenClassifier,
    cfg: ObstaclesConfig,
    *,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ObstacleRoutine | None:
    """For ``cocbot run``: None while ``[obstacles] enabled`` is false. The files are
    loaded and checked before the run."""
    if not cfg.enabled:
        log.info(format_event("obstacles_off") + " - [obstacles] enabled is false")
        return None
    log.info(format_event("obstacles_on", dry_run=cfg.dry_run, max_price=cfg.max_price))
    files = load_upgrade_files(config)
    memory = obstacle_log(config.logging.dir)
    factory = make_flow_factory(
        config, classifier, cfg, files, memory, save=save, sleep=sleep, clock=clock
    )
    return ObstacleRoutine(cfg, factory, memory, settle_s=config.village.settle_s)
