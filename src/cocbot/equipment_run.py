"""Hero equipment in ``cocbot run``: ``EquipmentRoutine.wrap(village)`` is a village
handler (the chores first, then at most one ``equipment_flow.EquipmentFlow`` call).

A call starts when ``[equipment] enabled``, the village has been on screen for
``village.settle_s``, no collect tap was sent in this tick, ``interval_s`` passed since
the last call, no back-off is running and the sliding hour allows another upgrade (a call
may upgrade up to ``max_upgrades_per_call`` items, and never more than the hour leaves).

An item whose dialog was refused is not chosen again for ``refused_backoff_s``; a call
that found no village with nothing open (``not_ready``, nothing tapped) is retried in a
later tick; any other outcome but an upgrade or nothing to do backs the whole routine off
for ``refused_backoff_s``. Only ``unproven`` (Confirm was tapped, the purchase not seen)
stops the routine for the run. Farming is never stopped: errors are caught here.
"""

import logging
import time
from collections.abc import Callable

from cocbot.config import Config
from cocbot.device import Device
from cocbot.equipment_config import EquipmentConfig
from cocbot.equipment_flow import EquipmentFlow, EquipmentResult, EquipmentStatus
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.equipment")

HOUR_S = 3600.0
FlowFactory = Callable[[Device], EquipmentFlow]
_QUIET = ("not_village", "settling", "collected", "interval")
_FINE = (EquipmentStatus.UPGRADED, EquipmentStatus.NOTHING, EquipmentStatus.DRY_RUN)


class EquipmentRoutine:
    """One instance lives for the whole run."""

    def __init__(self, cfg: EquipmentConfig, flow: FlowFactory, *, settle_s: float) -> None:
        self._cfg = cfg
        self._flow = flow
        self._settle_s = settle_s
        self.last_call: float | None = None
        self.upgrades: list[float] = []
        self.backed_off: dict[str, float] = {}
        self.paused_until: float | None = None
        self.results: list[EquipmentResult] = []
        self.stopped: str | None = None
        self._waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    def left_this_hour(self, now: float) -> int:
        recent = [at for at in self.upgrades if now - at < HOUR_S]
        return max(0, self._cfg.max_upgrades_per_hour - len(recent))

    def not_now(self, ctx: TickContext) -> str | None:
        if self.stopped is not None:
            return "stopped"
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self.last_call is not None and ctx.now - self.last_call < self._cfg.interval_s:
            return "interval"
        if self.paused_until is not None and ctx.now < self.paused_until:
            return "backed_off"
        if self.left_this_hour(ctx.now) == 0:
            return "hour_limit"
        return None

    def skip(self, now: float) -> frozenset[str]:
        return frozenset(item for item, until in self.backed_off.items() if now < until)

    def handle(self, ctx: TickContext) -> None:
        why = self.not_now(ctx)
        if why is not None:
            if why != self._waiting and why not in _QUIET:
                log.info(format_event("equipment_wait", why=why))
            self._waiting = why
            return
        self._waiting = None
        limit = min(self._cfg.max_upgrades_per_call, self.left_this_hour(ctx.now))
        try:
            result = self._flow(ctx.device).run(limit, self.skip(ctx.now))
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("equipment_interrupted"))
            raise
        except BotError as exc:
            why = " ".join(str(exc).split())
            result = EquipmentResult(EquipmentStatus.UNKNOWN, why, taps=["?"])
        self.after(result, ctx.now)

    def after(self, result: EquipmentResult, now: float) -> None:
        self.results.append(result)
        if result.status is EquipmentStatus.NOT_READY:
            return  # nothing tapped: a later tick tries again
        self.last_call = now
        self.upgrades.extend(now for _ in result.upgraded)
        backoff = self._cfg.refused_backoff_s
        if result.refused is not None:
            self.backed_off[result.refused] = now + backoff
        if result.status is EquipmentStatus.UNPROVEN:
            self.stopped = result.reason
            log.warning(
                format_event("equipment_stopped") + f" - {result.reason}; none more this run"
            )
        elif result.status not in _FINE and result.status is not EquipmentStatus.REFUSED:
            self.paused_until = now + backoff
            log.warning(
                format_event("equipment_backoff", s=backoff)
                + f" - {result.status.value}: {result.reason or '-'}"
            )


def make_flow_factory(
    classifier: ScreenClassifier,
    cfg: EquipmentConfig,
    *,
    dump: Callable[[Frame, str], None],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> FlowFactory:
    def is_village(frame: Frame) -> bool:
        return classifier.classify(frame).screen is Screen.VILLAGE

    def factory(device: Device) -> EquipmentFlow:
        return EquipmentFlow(device, is_village, cfg, dump=dump, sleep=sleep, clock=clock)

    return factory


def make_equipment(
    config: Config,
    classifier: ScreenClassifier,
    *,
    dump: Callable[[Frame, str], None],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> EquipmentRoutine | None:
    """The routine of ``cocbot run``; None while ``[equipment] enabled`` is false."""
    cfg = config.equipment
    if not cfg.enabled:
        return None
    log.info(format_event("equipment_on", dry_run=cfg.dry_run, interval_s=cfg.interval_s))
    factory = make_flow_factory(classifier, cfg, dump=dump, sleep=sleep, clock=clock)
    return EquipmentRoutine(cfg, factory, settle_s=config.village.settle_s)
