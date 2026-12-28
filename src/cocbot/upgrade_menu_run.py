"""The builder menu in ``cocbot run --upgrade`` and in ``cocbot upgrade --menu``.

``MenuScheduler`` decides when ``upgrade_menu_flow.MenuUpgrade`` runs, with accounting
of its own beside the wall path (``upgrade_run.Upgrader``):

- ``[upgrade.menu] enabled`` (off by default; ``make_menu_scheduler`` returns None then);
- fewer than ``menu_max_total`` confirms in this run and ``menu_max_per_hour`` in the last
  hour (a confirm counts, whether or not its payment was proven; walls never count);
  at the limits a call still runs for walls alone while walls are due (below);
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

Walls from the menu (``menu_walls``, ``walls_first_when_full``; off by default) are paid
from ``[upgrade] resources`` at least ``farm.full_fraction`` full and have limits of their
own: each call may buy ``wall_budget`` walls (``walls_max_per_call`` with
``walls_first_when_full``, else one), never more than ``walls_max_per_hour`` in a sliding
hour (every confirm and ring use of a wall call counts). They count toward nothing else:
not ``menu_max_total`` / ``menu_max_per_hour``, not the wall path's ``max_upgrades``.
Walls are due while such a storage is full (``walls_due``): a storage that became full
since the last call reopens the menu before ``menu_retry_s``.

A locked Windows session (``SessionLocked``, ``MenuLocked``) is not a failure of the
menu: the call ends, the menu is not stopped, the call does not count toward the
interval (``started``) and counts toward ``menu_max_total`` / ``menu_max_per_hour`` only
when its confirm went out before the lock; the supervisor pauses and the menu runs again
after the unlock. ``run_menu`` also reads a call that failed while the session is locked
now (a tap the game swallowed at the moment of the lock: "the menu did not open") as such.

Not built yet, refused by configuration: paid "New" rows (``new_buildings``) and the
town hall (``town_hall``) are switched off with a warning (``menu_not_implemented``)
whatever the file says. FREE "New" rows (``new_free``) are placed
(``upgrade_menu_place``).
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
from cocbot.upgrade_dialog_title import title_known
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_dump import MenuDump, menu_dump_for
from cocbot.upgrade_menu_flow import MenuUpgrade
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_screens import read_builders, read_hud
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_verify import BuilderReader
from cocbot.upgrade_menu_walls_only import NO_WALL_LEFT
from cocbot.upgrade_priority import (
    KEPT_FOR_WALLS,
    WALL_PAY,
    PriorityChooser,
    UpgradeChooser,
    load_priority,
)
from cocbot.upgrade_result import GOES_ON, MenuLocked, MenuResult, UpgradeStatus
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.vision import ScreenClassifier

if TYPE_CHECKING:
    from cocbot.upgrade_run import UpgradeFiles

log = logging.getLogger("cocbot.upgrade")

# Starts one menu call on the device: the walls it may buy, whether a building may be.
MenuStarter = Callable[[Device, int, bool], MenuResult]
WallsDue = Callable[[TickContext], bool]
Capture = Callable[[Frame, str], None]
# Wait before an incomplete list is read again (a passing state, not a verdict).
INCOMPLETE_RETRY_S = 900
# The chooser's reasons when every builder is busy, or the last free one is kept for the
# walls: passing states too. One more may be free long before menu_retry_s (six hours) is
# over, so the list is read again like this.
NO_BUILDER = "no free builder"
PASSING = (NO_BUILDER, KEPT_FOR_WALLS)
# How long a list read with every builder busy holds while the village shows none free: a
# FREE row that needs no builder may come meanwhile.
BUSY_LIST_S = 7200
# Waits after the first and the second call in a row aborted for free; the third stops.
FREE_ABORT_WAITS_S = (600.0, 1800.0)
MAX_FREE_ABORTS = len(FREE_ABORT_WAITS_S) + 1
# Ends a locked session cannot explain (a dry run; the payment, read by vision alone after
# the confirm): they stand whatever the lock says.
KEPT_WHEN_LOCKED = frozenset(
    {UpgradeStatus.DRY_RUN, UpgradeStatus.UNVERIFIED, UpgradeStatus.STOP_SUPERVISED}
)
# Features of the design that this version does not carry out.
NOT_IMPLEMENTED = ("new_buildings", "town_hall")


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

    def __init__(
        self,
        cfg: MenuConfig,
        start: MenuStarter,
        *,
        min_interval_s: float,
        walls_due: WallsDue | None = None,
        builders: BuilderReader = read_builders,
    ) -> None:
        self._cfg = cfg
        self._builders = builders
        self._start = start
        self._min_interval_s = min_interval_s
        self._walls_due = walls_due or (lambda ctx: False)
        # Every wall a call may have upgraded (one entry per confirm or ring use).
        self.wall_buys: list[float] = []
        self._due_at_call = False
        self.started: list[float] = []
        # Calls that sent the confirm, and those whose payment was proven.
        self.purchases: list[float] = []
        self.verified: list[float] = []
        self.results: list[MenuResult] = []
        self.stopped: str | None = None
        # A stop of the menu that ends the wall path too (``upgrade_danger``).
        self.danger: str | None = None
        self._retry_at: float | None = None
        # Past the purchase limits: when the list is read again for a FREE row.
        self._free_at = 0.0
        self._reopen: dict[str, int] = {}
        # The whole list was read with every builder busy: until then it is opened only when
        # the counter in the village shows a free one.
        self._busy_until = 0.0
        # Calls in a row aborted for free, and until when the next one waits for that.
        self.free_aborts = 0
        self.resume_at: float | None = None

    def not_now(self, ctx: TickContext) -> str | None:
        """Why the menu does not run in this tick (the common gates are the caller's)."""
        if self.stopped is not None:
            return "menu_stopped"
        limit = self._limit(ctx.now)
        due = self.wall_budget(ctx.now) > 0 and self._walls_due(ctx)
        if self._cfg.walls_only:
            if not due:
                return "walls_not_due"
        elif limit is not None and not due:
            # A FREE row is no purchase: past the limits it is still looked for.
            if not self._cfg.new_free or ctx.now < self._free_at:
                return limit
        if self.started and ctx.now - self.started[-1] < self._min_interval_s:
            return "menu_interval"
        if self.resume_at is not None and ctx.now < self.resume_at:
            return "menu_backoff"
        if ctx.now < self._busy_until:
            count = self._builders(ctx.frame, Screen.VILLAGE)
            if count is not None:
                return None if count[0] else "no_builder"
        newly_due = due and not self._due_at_call
        if self._retry_at is not None and ctx.now < self._retry_at and not self._reopened(ctx):
            return None if newly_due else "menu_retry"
        return None

    def _limit(self, now: float) -> str | None:
        """Why the menu's purchase limits leave no room for a building or hero."""
        cfg = self._cfg
        if len(self.purchases) >= cfg.menu_max_total:
            return "menu_run_limit"
        if sum(1 for at in self.purchases if now - at < HOUR_S) >= cfg.menu_max_per_hour:
            return "menu_hour_limit"
        return None

    def wall_budget(self, now: float) -> int:
        """The walls the next call may buy (0: none)."""
        cfg = self._cfg
        if not cfg.walls:
            return 0
        per_call = cfg.walls_max_per_call if cfg.walls_first_when_full else 1
        hour = sum(1 for at in self.wall_buys if now - at < HOUR_S)
        return max(0, min(per_call, cfg.walls_max_per_hour - hour))

    def _count(self, now: float, result: MenuResult) -> None:
        """A wall call's confirms and ring uses count as walls, any other confirm as a
        purchase of the menu."""
        walls = result.wall_inputs
        if walls:
            self.wall_buys.extend([now] * walls)
        elif "menu_confirm" in result.taps:
            self.purchases.append(now)

    def hero_buys(self) -> int:
        """The hero upgrades this run has confirmed (proven or not)."""
        return sum(1 for r in self.results if r.kind == "hero" and "menu_confirm" in r.taps)

    def _reopened(self, ctx: TickContext) -> bool:
        """A storage now holds a price the last list found too expensive."""
        for name, price in self._reopen.items():
            value = getattr(ctx.state.resources, name, None)
            if value is not None and value - self._cfg.reserve(name) >= price:
                return True
        return False

    def step(self, ctx: TickContext) -> MenuResult:
        self.started.append(ctx.now)
        budget, buildings = self.wall_budget(ctx.now), self._limit(ctx.now) is None
        buildings = buildings and not self._cfg.walls_only
        self._due_at_call = budget > 0 and self._walls_due(ctx)
        log.info(
            format_event("menu_call", number=len(self.started), walls=budget, buildings=buildings)
        )
        try:
            result = self._start(ctx.device, budget, buildings)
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
        self._count(ctx.now, result)
        if result.status is UpgradeStatus.DONE:
            self.verified.append(ctx.now)
        self._retry_at, self._reopen = None, {}
        if result.taps:
            busy = result.complete and result.reason == NO_BUILDER
            self._busy_until = ctx.now + BUSY_LIST_S if busy else 0.0
        if result.status in GOES_ON:
            self.resume_at = None
            # Nothing left to buy because the rows were given up is no sign that dialogs
            # work: the aborts before it still count, and the next one may stop the menu.
            if result.status is UpgradeStatus.DONE or not result.dialogs_failing:
                self.free_aborts = 0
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
            # Walls due and none bought (a counter was not read) is a passing state too.
            due = self._due_at_call and result.reason != NO_WALL_LEFT
            passing = not result.complete or result.reason in PASSING or due
            wait = INCOMPLETE_RETRY_S if passing else self._cfg.menu_retry_s
            self._retry_at = ctx.now + wait
            self._reopen = {} if result.decided else dict(result.cheapest)
        # A purchase means that no FREE row was there; any other end (a FREE row placed, a
        # call that was skipped) says nothing about the next one.
        wait = self._cfg.menu_retry_s if "menu_confirm" in result.taps else INCOMPLETE_RETRY_S
        self._free_at = ctx.now + wait if self._retry_at is None else self._retry_at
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
            assert isinstance(exc, MenuLocked)
            self._count(ctx.now, exc.result)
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
    paid from ``wall_resources`` at least ``wall_min_fill`` full. A building or hero whose
    dialog title was never cut (the Archer Queen's) is not chosen."""
    caps = game_caps()
    table = load_priority(cfg.priority_file, caps)
    return PriorityChooser(
        table,
        cfg,
        caps,
        wall_resources=wall_resources,
        wall_min_fill=wall_min_fill,
        dialog_known=title_known,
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
    walls: int = 1,
    dump: MenuDump | None = None,
    buildings: bool = True,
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
        buildings=buildings,
    )


def walls_due_for(config: Config) -> WallsDue:
    """Walls are due while gold or elixir of ``[upgrade] resources`` is at least
    ``farm.full_fraction`` full (by the counters of the tick)."""
    names = [name for name in config.upgrade.resources if name in WALL_PAY]

    def due(ctx: TickContext) -> bool:
        for name in names:
            value = getattr(ctx.state.resources, name, None)
            capacity = config.farm.capacity(name)
            if value is not None and capacity and value >= config.farm.full_fraction * capacity:
                return True
        return False

    return due


def _walls_ready(config: Config) -> bool:
    """Whether the price cap and the size of a storage that pays walls are known."""
    paying = [name for name in config.upgrade.resources if name in WALL_PAY]
    return config.upgrade.town_hall_level > 0 and any(config.farm.capacity(n) for n in paying)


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
    if cfg.walls_only and not _walls_ready(config):
        log.warning(
            format_event("menu_walls_only_off")
            + " - no wall is bought: set upgrade.town_hall_level and the farm capacity of"
            " a resource of upgrade.resources"
        )
    if cfg.decide_only:
        log.info(format_event("menu_decide_only") + " - the menu is read, nothing is bought")
    dump = menu_dump_for(config.logging.dir)

    def start(device: Device, walls: int, buildings: bool) -> MenuResult:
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
            buildings=buildings,
        )
        return run_menu(upgrade, device)

    return MenuScheduler(
        cfg, start, min_interval_s=config.upgrade.min_interval_s, walls_due=walls_due_for(config)
    )
