"""The Builder's Apprentice in ``cocbot run`` (``[apprentice] enabled``).

``ApprenticeRoutine.wrap(village)`` is a village handler: the village chores (and what
wraps them inside: upgrade, army) first, then one ``ApprenticeFlow`` call when one is due:
the village has been on screen for ``village.settle_s``, no collect tap was sent in this
tick, and the next look is due. After a call the next look is due ``interval_s`` later
(assigned, not ready), ``backoff_s`` later (refused), ``SKIP_S`` later (skipped: nothing
was sent); an error out of the call backs off like a refusal. A "Confirm" sent but not
proven (``DANGER``) ends the routine for the run.
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from cocbot import scaled
from cocbot.apprentice_config import ApprenticeConfig
from cocbot.apprentice_flow import ApprenticeFlow, ApprenticeResult, Saver, Status
from cocbot.apprentice_vision import FRAME
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.unknown_dump import SUBDIR
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.apprentice")

SKIP_S = 60.0


def apprentice_saver(capture_dir: Path) -> Saver:
    """Saves into ``<capture dir>/unknown`` (gitignored); never raises."""

    def save(frame: Frame, label: str) -> None:
        try:
            path = save_png(frame, capture_dir / SUBDIR, label, datetime.now(UTC))
        except (OSError, ValueError) as exc:
            log.warning(format_event("apprentice_save_failed", error=exc))
            return
        log.info(format_event("apprentice_saved", path=path, label=label))

    return save


def make_flow(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ApprenticeFlow:
    if config.size != FRAME:
        raise VisionError(f"the apprentice knows {FRAME} frames only, not {config.size}")
    return ApprenticeFlow(
        device,
        classifier,
        sleep=sleep,
        clock=clock,
        save=apprentice_saver(config.capture.dir),
        wait_s=config.apprentice.wait_s,
    )


class ApprenticeRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: ApprenticeConfig,
        settle_s: float,
        start: Callable[[Device], ApprenticeResult],
    ) -> None:
        self._cfg = cfg
        self._settle_s = settle_s
        self._start = start
        self.next_at: float | None = None
        self.results: list[ApprenticeResult] = []
        self.stopped: str | None = None
        self._told_wide = False

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    def not_now(self, ctx: TickContext) -> str | None:
        """Why no call starts in this tick; None when one is due."""
        if self.stopped is not None:
            return "stopped"
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if scaled.wide():
            # Neither his window nor "Speed up ...?" was seen on 16:9, and both have gems.
            if not self._told_wide:
                self._told_wide = True
                log.info(format_event("apprentice_skipped", why="not ready on a 16:9 screen yet"))
            return "wide"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self.next_at is not None and ctx.now < self.next_at:
            return "interval"
        return None

    def handle(self, ctx: TickContext) -> None:
        if self.not_now(ctx) is not None:
            return
        # Backed off before the call: an error that escapes it (a screenshot, an input,
        # a locked session) waits ``backoff_s`` like a refusal instead of a new call on
        # every tick.
        self.next_at = ctx.now + self._cfg.backoff_s
        result = self._start(ctx.device)
        self.results.append(result)
        delays = {
            Status.REFUSED: self._cfg.backoff_s,
            Status.SKIPPED: SKIP_S,
        }
        self.next_at = ctx.now + delays.get(result.status, self._cfg.interval_s)
        if result.status is Status.DANGER:
            self.stopped = result.reason
            log.warning(format_event("apprentice_stopped", reason=result.reason))


def make_apprentice_routine(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ApprenticeRoutine | None:
    """For ``cocbot run``: None while ``[apprentice] enabled`` is false."""
    if not config.apprentice.enabled:
        return None
    if config.size != FRAME:
        raise VisionError(f"the apprentice knows {FRAME} frames only, not {config.size}")

    def start(device: Device) -> ApprenticeResult:
        return make_flow(config, classifier, device, sleep=sleep, clock=clock).run()

    return ApprenticeRoutine(config.apprentice, config.village.settle_s, start)


def chain(
    inner: Callable[[Handler], Handler] | None, outer: Callable[[Handler], Handler]
) -> Callable[[Handler], Handler]:
    """``outer`` wrapped around ``inner`` (village, inner, outer)."""
    if inner is None:
        return outer
    first = inner
    return lambda village: outer(first(village))
