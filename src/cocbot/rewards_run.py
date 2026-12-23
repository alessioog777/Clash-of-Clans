"""Collecting rewards in ``cocbot run`` (``[rewards] enabled``).

``RewardRoutine.wrap(village)`` goes around every other village handler, like the
obstacles: only a tick in which nothing else sent an input is free for a call. A call
starts when the village has settled, ``interval_s`` (after a call that did not end well
``backoff_s``) is over and the daily limit leaves a claim. A call that does not find its
way back to the village, or after which gems are missing, stops this routine for the run,
never the farm. One that was cut off (a locked session) with the bar of the loot cart
perhaps open is tidied up on the next village tick before anything else runs.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, VisionError, WindowMinimized
from cocbot.farm_config import STORAGE_NAMES
from cocbot.obstacles_run import MAX_TIDY_TICKS, InputCounter
from cocbot.rewards_config import RewardsConfig
from cocbot.rewards_flow import RewardFlow
from cocbot.rewards_hand import Hand, Saver
from cocbot.rewards_layout import FRAME
from cocbot.rewards_result import FINE, STOPS, RewardResult, RewardStatus
from cocbot.rewards_state import RewardLog, reward_log
from cocbot.rewards_tap import DryStop, RewardsError, RewardTapper
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.village import read_resources
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.rewards")

# A call that did not find the plain village (nothing sent) is tried again after this.
RETRY_S = 300.0


class Flow(Protocol):
    """What the routine needs of ``RewardFlow``."""

    @property
    def selected(self) -> bool: ...

    @property
    def taps(self) -> tuple[str, ...]: ...

    def run(self) -> RewardResult: ...

    def tidy(self) -> bool: ...


FlowFactory = Callable[[Device], Flow]


class RewardRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self, cfg: RewardsConfig, flow: FlowFactory, memory: RewardLog, *, settle_s: float
    ) -> None:
        self._cfg = cfg
        self._flow = flow
        self._memory = memory
        self._settle_s = settle_s
        self.next_at: float | None = None
        self.stopped: str | None = None
        self.results: list[RewardResult] = []
        # A call was cut off and may have left the bar of the cart open.
        self.untidy = False
        self._tidy_tries = 0
        self._waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            if self.untidy and ctx.classification.screen is Screen.VILLAGE:
                self._tidy(ctx)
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
        if self._memory.claimed_today() >= self._cfg.max_per_day:
            return "day_limit"
        return None

    def handle(self, ctx: TickContext, *, tick_used: bool) -> None:
        why = self.not_now(ctx, tick_used)
        if why is None:
            self._waiting = None
            self._call(ctx)
        elif why != self._waiting and why != "tick_used":
            log.info(format_event("rewards_wait", why=why))
            self._waiting = why

    def _call(self, ctx: TickContext) -> None:
        log.info(format_event("rewards_call", number=len(self.results) + 1))
        # Before the call: an error out of it waits like a call that did not end well.
        self.next_at = ctx.now + self._cfg.backoff_s
        flow = self._flow(ctx.device)
        try:
            result = flow.run()
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("rewards_interrupted"))
            raise
        except (RewardsError, DryStop) as exc:
            self._stop(f"an input was refused: {' '.join(str(exc).split())}")
            return
        except BotError as exc:
            log.warning(format_event("rewards_failed", why=" ".join(str(exc).split())))
            raise
        finally:
            self.untidy = flow.selected
            if {"cart_collect", "pass_claim", "achievement"} & set(flow.taps):
                stale = dict.fromkeys((*STORAGE_NAMES, "gems"), None)
                ctx.state.resources = replace(ctx.state.resources, **stale)
                ctx.state.resources_at = ctx.now
        self.results.append(result)
        if result.status in STOPS:
            self._stop(f"{result.status.value}: {result.reason or '-'}")
        elif result.status in FINE:
            self.next_at = ctx.now + self._cfg.interval_s
        elif result.status is RewardStatus.NOT_READY:
            self.next_at = ctx.now + RETRY_S
        else:
            wait = {"status": result.status.value, "wait_s": self._cfg.backoff_s}
            log.info(format_event("rewards_backoff", **wait))

    def _tidy(self, ctx: TickContext) -> None:
        """The tick is over afterwards: the next one classifies a fresh frame. A popup in the
        way passes, so this is tried on up to ``MAX_TIDY_TICKS`` village ticks."""
        self._tidy_tries += 1
        last = self._tidy_tries >= MAX_TIDY_TICKS
        flow = self._flow(ctx.device)
        try:
            clean = flow.tidy()
        except (RewardsError, DryStop) as exc:
            clean, last = False, True
            log.warning(format_event("rewards_failed", why=" ".join(str(exc).split())))
        log.info(format_event("rewards_tidied", clean=clean, taps=len(flow.taps)))
        if clean or last:
            self.untidy, self._tidy_tries = False, 0
        if last and not clean:
            self._stop("a selection of a cut-off call stayed")

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(
            format_event("rewards_stopped") + f" - {why}; no more rewards are collected in this run"
        )


def make_flow_factory(
    config: Config,
    classifier: ScreenClassifier,
    memory: RewardLog,
    *,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[Device], RewardFlow]:
    if config.size != FRAME:
        raise VisionError(f"the rewards are known on {FRAME} frames only, not {config.size}")
    files = load_upgrade_files(config)
    collect, counters = files.village.collect, files.village.counters

    def factory(device: Device) -> RewardFlow:
        hand = Hand(
            device=device,
            eyes=UpgradeTapper(device, classifier, files.layout, collect, clock, cost_cap=0),
            tapper=RewardTapper(device, sleep),
            config=config,
            memory=memory,
            result=RewardResult(),
            read_hud=lambda frame: read_resources(frame, counters),
            save=save,
            sleep=sleep,
            clock=clock,
        )
        return RewardFlow(hand, config, collect)

    return factory


def make_rewards(
    config: Config,
    classifier: ScreenClassifier,
    *,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> RewardRoutine | None:
    """For ``cocbot run``: None while ``[rewards] enabled`` is false. The files are loaded
    and checked before the run."""
    cfg = config.rewards
    if not cfg.enabled:
        return None
    log.info(format_event("rewards_on", dry_run=cfg.dry_run))
    memory = reward_log(config.logging.dir)
    factory = make_flow_factory(config, classifier, memory, save=save, sleep=sleep, clock=clock)
    return RewardRoutine(cfg, factory, memory, settle_s=config.village.settle_s)
