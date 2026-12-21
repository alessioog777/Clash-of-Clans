"""Lab research in ``cocbot run --research`` and in ``cocbot research``.

``ResearchScheduler`` decides when ``research_flow.ResearchCall`` runs. Its ``wrap``
wraps the village handler (inside the farm: chores, upgrade, research, attack); a call
starts only when every gate passes, so a tick without one goes on to farm as before:

- ``[research] enabled`` (``make_research`` returns None while it is false);
- the tick's screen is the village, settled for ``village.settle_s``, no collect tap
  in this tick, research not stopped;
- fewer than ``max_per_run`` calls that tapped a row in this run;
- ``interval_s`` since the last call, the backoff and the retry waits below;
- at least one research storage (elixir, dark elixir) read at least ``min_fill`` of its
  ``farm.<name>_capacity`` (no read: ``resources_unknown``, below: ``not_full``): the
  menu is not even opened otherwise.

The statuses go as the builder menu's (``upgrade_menu_run.MenuScheduler``): ``done``,
``skipped`` and ``nothing_eligible`` go on; the lab busy ("0/1" on its tab) and nothing
to research wait ``retry_s``; ``dry_run`` (the row was tapped and its dialog checked, or
a dry-run device logged the first tap) ends research for the run quietly; a call aborted
for free before the row's tap waits ``FREE_ABORT_WAITS_S`` (``research_backoff``), the
third in a row stops; anything else stops research for the run (``research_stopped``).
A locked Windows session or a minimized window that ends a call stops nothing and does
not count toward ``interval_s``. Farming and upgrading are never stopped by research.
"""

import logging
import time
from collections.abc import Callable, Mapping

from cocbot.config import Config
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.farm_config import STORAGE_NAMES
from cocbot.research_choose import full_storages
from cocbot.research_config import ResearchConfig
from cocbot.research_flow import ResearchCall, ResearchResult
from cocbot.research_names import research_mask
from cocbot.research_tap import ResearchTapper
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade_menu_dump import MenuDump, menu_dump_for
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_run import FREE_ABORT_WAITS_S, MAX_FREE_ABORTS
from cocbot.upgrade_menu_screens import read_hud
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_verify import Capture
from cocbot.upgrade_result import GOES_ON, UpgradeStatus
from cocbot.upgrade_run import UpgradeFiles, capture_saver, load_upgrade_files
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.research")

ResearchStarter = Callable[[Device], ResearchResult]


class ResearchScheduler:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: ResearchConfig,
        start: ResearchStarter,
        *,
        storage_caps: Mapping[str, int | None],
        settle_s: float,
        check_screen: Callable[[Device], Screen] | None = None,
    ) -> None:
        self._cfg = cfg
        self._start = start
        self._caps = dict(storage_caps)
        self._settle_s = settle_s
        self._check_screen = check_screen
        self.started: list[float] = []
        # Calls that tapped a row of the lab's list.
        self.entries: list[float] = []
        self.results: list[ResearchResult] = []
        self.stopped: str | None = None
        self.free_aborts = 0
        self.resume_at: float | None = None
        self.retry_at: float | None = None
        self._waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    def handle(self, ctx: TickContext) -> None:
        why = self.not_now(ctx)
        if why is not None:
            if why != self._waiting:
                log.info(format_event("research_wait", why=why))
            self._waiting = why
            return
        self._waiting = None
        self.step(ctx)

    def not_now(self, ctx: TickContext) -> str | None:
        """Why no call starts in this tick; None when one is due."""
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self.stopped is not None:
            return "stopped"
        if len(self.entries) >= self._cfg.max_per_run:
            return "run_limit"
        if self.started and ctx.now - self.started[-1] < self._cfg.interval_s:
            return "interval"
        if self.resume_at is not None and ctx.now < self.resume_at:
            return "backoff"
        if self.retry_at is not None and ctx.now < self.retry_at:
            return "retry"
        values = {name: getattr(ctx.state.resources, name, None) for name in STORAGE_NAMES}
        if not full_storages(values, self._caps, self._cfg.min_fill):
            known = any(values.get(name) is not None for name in ("elixir", "dark_elixir"))
            return "not_full" if known else "resources_unknown"
        return None

    def step(self, ctx: TickContext) -> ResearchResult:
        self.started.append(ctx.now)
        log.info(format_event("research_call", number=len(self.started)))
        try:
            result = self._start(ctx.device)
        except (SessionLocked, WindowMinimized) as exc:
            # Input stopped from outside (a locked session, a minimized window): no
            # failure of the call; it is tried again once the supervisor goes on.
            self.started.pop()
            why = " ".join(str(exc).split())
            log.warning(format_event("research_interrupted", why=type(exc).__name__) + f" - {why}")
            raise
        except BotError as exc:
            self.stop(f"the research call failed: {' '.join(str(exc).split())}")
            raise
        except BaseException:
            self.stop("the research call was interrupted")
            raise
        self.results.append(result)
        if "lab_entry" in result.taps:
            self.entries.append(ctx.now)
        if result.status in GOES_ON:
            self.free_aborts, self.resume_at = 0, None
        if result.status is UpgradeStatus.DRY_RUN:
            self.stopped = "dry run"
            log.info(format_event("research_dry_run_done") + " - no more research in this run")
        elif result.free_abort:
            self._back_off(ctx.now, result.reason)
        elif result.status not in GOES_ON:
            self.stop(f"research status {result.status.value}: {result.reason or '-'}")
        elif result.lab_busy or result.status is UpgradeStatus.NOTHING_ELIGIBLE:
            self.retry_at = ctx.now + self._cfg.retry_s
        if result.taps and self.stopped is None and self._check_screen is not None:
            self._at_village(ctx.device)
        return result

    def _at_village(self, device: Device) -> None:
        """Research stops when a fresh frame does not show the village."""
        assert self._check_screen is not None
        try:
            screen = self._check_screen(device)
        except BotError as exc:
            self.stop(f"the village could not be verified: {' '.join(str(exc).split())}")
            return
        if screen is not Screen.VILLAGE:
            self.stop(f"the screen after the research call is {screen.value}")

    def _back_off(self, now: float, reason: str) -> None:
        self.free_aborts += 1
        if self.free_aborts >= MAX_FREE_ABORTS:
            self.stop(f"{self.free_aborts} calls in a row aborted before the row's tap: {reason}")
            return
        wait = FREE_ABORT_WAITS_S[self.free_aborts - 1]
        self.resume_at = now + wait
        log.warning(
            format_event("research_backoff", aborts=self.free_aborts, wait_s=wait)
            + f" - {reason or '-'}"
        )

    def stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("research_stopped") + f" - {why}; no more research in this run")


def storage_caps(config: Config) -> dict[str, int | None]:
    return {name: config.farm.capacity(name) or None for name in STORAGE_NAMES}


def warn_unreadable(cfg: ResearchConfig) -> None:
    """Once at the start: a unit of the priority without a name mask is never chosen."""
    missing = [name for name in cfg.priority if research_mask(name) is None]
    if missing:
        log.warning(
            format_event("research_names_unread", units=",".join(missing))
            + " - their rows stay unknown until their names are cut from a capture"
        )


def make_research_call(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    files: UpgradeFiles,
    cfg: ResearchConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    capture: Capture | None = None,
    dump: MenuDump | None = None,
) -> ResearchCall:
    """One call of the research routine on ``device``."""
    counters = files.village.counters
    upgrade_tapper = UpgradeTapper(
        device, classifier, files.layout, files.village.collect, clock, cost_cap=0
    )
    home = MenuHome(
        upgrade_tapper,
        files.layout.size,
        sleep=sleep,
        clock=clock,
        after_tap_s=config.upgrade.after_tap_s,
    )
    return ResearchCall(
        cfg,
        MenuTapper(device, classifier, clock),
        ResearchTapper(device, classifier, clock),
        home,
        read_hud=lambda frame, screen: read_hud(frame, counters, screen),
        storage_caps=storage_caps(config),
        live=sends_input(device),
        after_tap_s=config.upgrade.after_tap_s,
        sleep=sleep,
        clock=clock,
        capture=capture,
        dump=dump,
    )


def make_research(
    config: Config,
    classifier: ScreenClassifier,
    cfg: ResearchConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ResearchScheduler | None:
    """For ``cocbot run --research``: None while ``[research] enabled`` is false. The
    files are loaded and checked before the run."""
    if not cfg.enabled:
        log.info(format_event("research_off") + " - [research] enabled is false")
        return None
    files = load_upgrade_files(config)
    warn_unreadable(cfg)
    if cfg.dry_run:
        log.info(
            format_event("research_dry_run") + " - the chosen row's dialog is checked, not paid"
        )
    capture = capture_saver(config.capture.dir)
    dump = menu_dump_for(config.logging.dir)

    def start(device: Device) -> ResearchResult:
        call = make_research_call(
            config, classifier, device, files, cfg,
            sleep=sleep, clock=clock, capture=capture, dump=dump,
        )  # fmt: skip
        return call.run()

    def check(device: Device) -> Screen:
        return classifier.classify(device.screenshot()).screen

    return ResearchScheduler(
        cfg,
        start,
        storage_caps=storage_caps(config),
        settle_s=config.village.settle_s,
        check_screen=check,
    )
