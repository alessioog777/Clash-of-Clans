"""The builder menu in ``cocbot run --upgrade`` and in ``cocbot upgrade --menu``.

``MenuScheduler`` decides when ``upgrade_menu_flow.MenuUpgrade`` runs, with accounting
of its own beside the wall path (``upgrade_run.Upgrader``):

- ``[upgrade.menu] enabled`` (off by default; ``make_menu_scheduler`` returns None then);
- fewer than ``menu_max_total`` confirms in this run and ``menu_max_per_hour`` in the last
  hour (a confirm counts, whether or not its payment was proven);
- ``upgrade.min_interval_s`` since the last menu call;
- after a list that offered nothing (or a ``decide_only`` decision) the menu waits
  ``menu_retry_s`` (an incomplete list: INCOMPLETE_RETRY_S), unless a storage now holds
  the cheapest price that was too expensive (plus its reserve).

``done``, ``skipped`` and ``nothing_eligible`` go on; ``dry_run`` ends the menu quietly.
A call aborted before any confirm that found its way home (``MenuResult.free_abort``: a
page not read twice alike, say) waits FREE_ABORT_WAITS_S (10 min after the first, 30 min
after the second in a row; ``menu_backoff``), the third in a row stops the menu; any call
that goes on starts that count again. Anything else (and a decision that disables the
menu) stops the menu path for the run (``menu_stopped``). The wall path is not stopped
by it, unless the call met a shared danger (``MenuResult.danger``, ``upgrade_danger``).

Walls from the menu (``menu_walls``, off by default) are chosen only when nothing else
can be bought, paid from ``[upgrade] resources`` at least ``farm.full_fraction`` full, and
only while the wall path's own limits (``max_upgrades``, ``max_upgrades_per_hour``) leave
room (``walls``, set by the caller before each ``step``); ``upgrade_run`` counts a
confirmed menu wall toward them as well.

A locked Windows session (``SessionLocked``, ``MenuLocked``) is not a failure of the
menu: the call ends, the menu is not stopped, the call does not count toward the
interval (``started``) and counts toward ``menu_max_total`` / ``menu_max_per_hour`` only
when its confirm went out before the lock; the supervisor pauses and the menu runs again
after the unlock. ``run_menu`` also reads a call that failed while the session is locked
now (a tap the game swallowed at the moment of the lock: "the menu did not open") as such.

Not built yet, refused by configuration: "New" rows (``new_buildings``, ``new_free``)
and the town hall (``town_hall``) are switched off with a warning
(``menu_not_implemented``) whatever the file says.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from cocbot.config import Config
from cocbot.device import Device, sends_input, session_locked
from cocbot.errors import BotError, SessionLocked
from cocbot.farm import HOUR_S
from cocbot.farm_config import STORAGE_NAMES
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import TickContext, format_event
from cocbot.upgrade_danger import shared_danger
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_dump import MenuDump, menu_dump_for
from cocbot.upgrade_menu_flow import MenuUpgrade
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_screens import read_builders, read_hud
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_priority import PriorityChooser, UpgradeChooser, load_priority
from cocbot.upgrade_result import GOES_ON, MenuLocked, MenuResult, UpgradeStatus
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.vision import ScreenClassifier

if TYPE_CHECKING:
    from cocbot.upgrade_run import UpgradeFiles

log = logging.getLogger("cocbot.upgrade")

# Starts one menu call on the device; the flag says whether a wall may be bought.
MenuStarter = Callable[[Device, bool], MenuResult]
Capture = Callable[[Frame, str], None]
# Wait before an incomplete list is read again (a passing state, not a verdict).
INCOMPLETE_RETRY_S = 900
# Waits after the first and the second call in a row aborted for free; the third stops.
FREE_ABORT_WAITS_S = (600.0, 1800.0)
MAX_FREE_ABORTS = len(FREE_ABORT_WAITS_S) + 1
# Ends a locked session cannot explain (a dry run; the payment, read by vision alone after
# the confirm): they stand whatever the lock says.
KEPT_WHEN_LOCKED = frozenset(
    {UpgradeStatus.DRY_RUN, UpgradeStatus.UNVERIFIED, UpgradeStatus.STOP_SUPERVISED}
)
# Features of the design that this version does not carry out.
NOT_IMPLEMENTED = ("new_buildings", "new_free", "town_hall")


def implemented(cfg: MenuConfig) -> MenuConfig:
    """``cfg`` with every feature that is not built yet switched off (with a warning)."""
    on = [name for name in NOT_IMPLEMENTED if getattr(cfg, name)]
    for name in on:
        log.warning(
            format_event("menu_not_implemented", setting=name) + " - switched off for this run"
        )
    return replace(cfg, **dict.fromkeys(on, False)) if on else cfg


class MenuScheduler:
    """One instance lives for the whole run."""

    def __init__(self, cfg: MenuConfig, start: MenuStarter, *, min_interval_s: float) -> None:
        self._cfg = cfg
        self._start = start
        self._min_interval_s = min_interval_s
        self.started: list[float] = []
        # Calls that sent the confirm, and those whose payment was proven.
        self.purchases: list[float] = []
        self.verified: list[float] = []
        self.results: list[MenuResult] = []
        self.stopped: str | None = None
        # A stop of the menu that ends the wall path too (``upgrade_danger``).
        self.danger: str | None = None
        self._retry_at: float | None = None
        self._reopen: dict[str, int] = {}
        # Whether a wall may be bought in the next step (the wall path's limits).
        self.walls = True
        # Calls in a row aborted for free, and until when the next one waits for that.
        self.free_aborts = 0
        self.resume_at: float | None = None

    def not_now(self, ctx: TickContext) -> str | None:
        """Why the menu does not run in this tick (the common gates are the caller's)."""
        cfg = self._cfg
        if self.stopped is not None:
            return "menu_stopped"
        if len(self.purchases) >= cfg.menu_max_total:
            return "menu_run_limit"
        if sum(1 for at in self.purchases if ctx.now - at < HOUR_S) >= cfg.menu_max_per_hour:
            return "menu_hour_limit"
        if self.started and ctx.now - self.started[-1] < self._min_interval_s:
            return "menu_interval"
        if self.resume_at is not None and ctx.now < self.resume_at:
            return "menu_backoff"
        if self._retry_at is not None and ctx.now < self._retry_at and not self._reopened(ctx):
            return "menu_retry"
        return None

    def _reopened(self, ctx: TickContext) -> bool:
        """A storage now holds a price the last list found too expensive."""
        for name, price in self._reopen.items():
            value = getattr(ctx.state.resources, name, None)
            if value is not None and value - self._cfg.reserve(name) >= price:
                return True
        return False

    def step(self, ctx: TickContext) -> MenuResult:
        self.started.append(ctx.now)
        log.info(format_event("menu_call", number=len(self.started)))
        try:
            result = self._start(ctx.device, self.walls)
        except SessionLocked as exc:
            self._interrupted(ctx, exc)
            raise
        except BotError as exc:
            self.stop(f"the menu call failed: {' '.join(str(exc).split())}")
            self.danger = shared_danger(exc)
            raise
        except BaseException:
            self.stop("the menu call was interrupted")
            raise
        self.results.append(result)
        if result.danger:
            self.danger = f"the menu call: {result.reason or '-'}"
        if "menu_confirm" in result.taps:
            self.purchases.append(ctx.now)
        if result.status is UpgradeStatus.DONE:
            self.verified.append(ctx.now)
        self._retry_at, self._reopen = None, {}
        if result.status in GOES_ON:
            self.free_aborts, self.resume_at = 0, None
        if result.status is UpgradeStatus.DRY_RUN:
            self.stopped = "dry run"
            log.info(format_event("menu_dry_run_done") + " - no more menu calls in this run")
        elif result.disable:
            self.stop(result.reason or "the decision disabled the menu")
        elif result.free_abort and result.status is UpgradeStatus.ABORTED:
            self._back_off(ctx.now, result.reason)
        elif result.status not in GOES_ON:
            self.stop(f"menu status {result.status.value}: {result.reason or '-'}")
        elif result.status is UpgradeStatus.NOTHING_ELIGIBLE or result.decided:
            wait = self._cfg.menu_retry_s if result.complete else INCOMPLETE_RETRY_S
            self._retry_at = ctx.now + wait
            self._reopen = {} if result.decided else dict(result.cheapest)
        return result

    def _back_off(self, now: float, reason: str) -> None:
        self.free_aborts += 1
        if self.free_aborts >= MAX_FREE_ABORTS:
            self.stop(f"{self.free_aborts} calls in a row aborted before any confirm: {reason}")
            return
        wait = FREE_ABORT_WAITS_S[self.free_aborts - 1]
        self.resume_at = now + wait
        log.warning(
            format_event("menu_backoff", aborts=self.free_aborts, wait_s=wait)
            + f" - nothing was bought: {reason or '-'}"
        )

    def _interrupted(self, ctx: TickContext, exc: SessionLocked) -> None:
        """The lock ended the call: nothing stops, only a sent confirm counts."""
        confirmed = isinstance(exc, MenuLocked) and exc.confirmed
        if isinstance(exc, MenuLocked):
            self.results.append(exc.result)
        if confirmed:
            self.purchases.append(ctx.now)
        else:
            # Nothing was bought: the call is tried again after the unlock, not later.
            self.started.pop()
        log.warning(format_event("menu_interrupted", reason="session_locked", confirmed=confirmed))

    def stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("menu_stopped") + f" - {why}; no more menu calls in this run")


def run_menu(upgrade: MenuUpgrade, device: Device) -> MenuResult:
    """``upgrade.run()``; ``MenuLocked`` when a locked session ended it (a tap refused
    for the lock, or a failure while the session is locked now)."""
    try:
        result = upgrade.run()
    except SessionLocked as exc:
        partial = upgrade.result(UpgradeStatus.ABORTED, "the Windows session is locked")
        raise MenuLocked(str(exc), partial) from exc
    failed = result.status not in GOES_ON and result.status not in KEPT_WHEN_LOCKED
    if failed and session_locked(device):
        raise MenuLocked(
            f"the Windows session is locked: the menu call ended {result.status.value}"
            f" ({result.reason or '-'})",
            result,
        )
    return result


def make_chooser(
    cfg: MenuConfig, wall_resources: tuple[str, ...] = ("gold",), wall_min_fill: float = 0.0
) -> UpgradeChooser:
    """The priority of ``cfg.priority_file``, checked against the game data; a wall is
    paid from ``wall_resources`` at least ``wall_min_fill`` full."""
    caps = game_caps()
    table = load_priority(cfg.priority_file, caps)
    return PriorityChooser(
        table, cfg, caps, wall_resources=wall_resources, wall_min_fill=wall_min_fill
    )


def config_chooser(config: Config, cfg: MenuConfig) -> UpgradeChooser:
    """``make_chooser`` with the walls paid as the wall path pays them."""
    return make_chooser(cfg, tuple(config.upgrade.resources), config.farm.full_fraction)


def make_menu_upgrade(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    files: "UpgradeFiles",
    chooser: UpgradeChooser,
    menu: MenuConfig,
    *,
    decide_only: bool,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    capture: Capture | None = None,
    walls: bool = True,
    dump: MenuDump | None = None,
) -> MenuUpgrade:
    """One call of the menu routine on ``device`` (``menu``: ``implemented`` already)."""
    counters = files.village.counters
    last: list[tuple[Frame, Screen, dict[str, int | None]]] = []

    def hud(frame: Frame, screen: Screen) -> dict[str, int | None]:
        # One read of the counters per frame serves every resource asked of it.
        if not last or last[0][0] is not frame or last[0][1] is not screen:
            last[:] = [(frame, screen, read_hud(frame, counters, screen))]
        return last[0][2]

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
    return MenuUpgrade(
        menu,
        chooser,
        MenuTapper(device, classifier, clock),
        home,
        read_hud=hud,
        read_builders=read_builders,
        storage_caps={name: config.farm.capacity(name) or None for name in STORAGE_NAMES},
        town_hall_level=config.upgrade.town_hall_level,
        decide_only=decide_only,
        live=sends_input(device),
        after_tap_s=config.upgrade.after_tap_s,
        verify_s=config.upgrade.verify_s,
        sleep=sleep,
        clock=clock,
        capture=capture,
        walls=walls,
        dump=dump,
    )


def make_menu_scheduler(
    config: Config,
    classifier: ScreenClassifier,
    files: "UpgradeFiles",
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    capture: Capture | None = None,
) -> MenuScheduler | None:
    """For ``cocbot run --upgrade``: None while ``[upgrade.menu] enabled`` is false. The
    priority file is loaded and checked before the run."""
    if not config.upgrade.menu.enabled:
        return None
    cfg = implemented(config.upgrade.menu)
    chooser = config_chooser(config, cfg)
    if cfg.decide_only:
        log.info(format_event("menu_decide_only") + " - the menu is read, nothing is bought")
    dump = menu_dump_for(config.logging.dir)

    def start(device: Device, walls: bool) -> MenuResult:
        upgrade = make_menu_upgrade(
            config,
            classifier,
            device,
            files,
            chooser,
            cfg,
            decide_only=cfg.decide_only,
            sleep=sleep,
            clock=clock,
            capture=capture,
            walls=walls,
            dump=dump,
        )
        return run_menu(upgrade, device)

    return MenuScheduler(cfg, start, min_interval_s=config.upgrade.min_interval_s)
