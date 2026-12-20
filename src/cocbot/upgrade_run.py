"""Upgrading in ``cocbot run --upgrade``: one wall upgrade between the village chores.

``Upgrader.wrap(village)`` is a village handler: it does the village chores first (read
the counters, collect) and then starts one ``upgrade.Upgrade`` call when one is due:

- the village has been on screen for ``village.settle_s`` and no collect tap was sent in
  this tick; the wall path was not stopped (``upgrade_danger``: apart from the menu);
- fewer than ``upgrade.max_upgrades`` upgrades in this run and ``max_upgrades_per_hour``
  in the last hour (an upgrade is a call that sent the confirm; skipped calls do not
  count), ``min_interval_s`` since the start of the last call;
- the counter of at least one resource of ``upgrade.resources`` (gold, elixir) was
  confirmed (two equal reads) since the last call forgot it, and that resource holds at
  least ``farm.full_fraction`` of its ``farm.<name>_capacity`` and at least the cost cap
  (the call itself chooses the fullest one, ``upgrade_storage``).

Otherwise ``upgrade_wait why=...`` is logged once per change of the reason. Every call
forgets the storage counters (as a farm attack does); ``done`` and ``skipped`` go on,
``dry_run`` ends upgrading for the run quietly (``upgrade_dry_run_done``: the dry call
logged its first tap), anything else stops it with a warning (``upgrade_stopped``), and
so do ``MAX_IDLE_ZOOMS`` skipped calls in a row that turned the wheel and tapped no wall
(the zoomed-out view is not found, or a popup keeps coming between the turns).
A call that a locked Windows session interrupts (``SessionLocked``) does not stop
upgrading; it counts as started. So does a call that ends aborted, stuck or not_home
while the session is locked now (a tap the game swallowed as Windows locked): it is
raised as ``SessionLocked`` instead of stopping upgrading; ``unverified`` stands.
Calls whose wall showed no button, walls at the town hall's last level and the menu's
free builders after a purchase are counted in ``upgrade_backoff.WallBackoff``.
With ``--attack`` too the composition is ``farm.wrap(upgrader.wrap(village))``: chores,
upgrade, attack.

An ``upgrade_dialog`` the supervisor meets is closed through ``UpgradeTapper.dialog_close``
(its budget: once per run); without ``--upgrade`` it gets no input at all.

With ``[upgrade.menu] enabled`` a menu call (``upgrade_menu_run.MenuScheduler``, its own
limits and accounting) comes first in a tick, under the same common gates (village,
settled, no collect tap, no shared stop, town hall level set). When it sent any input,
the tick ends there (the next tick classifies and settles again before a wall call); so
it does when it sent nothing but found the game away from the village (the tick's frame
is stale). When it sent nothing and offered nothing or skipped, the wall path runs in the
same tick under its own rules: walls stay the sink. Its taps (``menu_*``) never count as
wall upgrades or idle
zooms, but a wall bought from the menu (``menu_walls``) does: it counts toward
``max_upgrades`` and ``max_upgrades_per_hour``, and the menu may buy a wall only while
they leave room. A screen other than the village after a menu call that sent input stops upgrading
as after a wall call; a call that sent nothing does not look again. A menu call that a
locked session ends (``MenuLocked``) stops nothing; its confirm, if it went out, counts.
A screen other than the village (or no frame) after a call, while the session is locked
now, is the lock too: ``SessionLocked`` is raised, upgrading is not stopped and the
storage counters are forgotten.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from cocbot.config import Config
from cocbot.device import Device, session_locked
from cocbot.errors import BotError, SessionLocked, VisionError
from cocbot.farm import HOUR_S
from cocbot.farm_config import STORAGE_NAMES
from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.silent_call import retry_later
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade import GOES_ON, Upgrade, UpgradeResult, UpgradeStatus, WallCursor
from cocbot.upgrade_backoff import WallBackoff
from cocbot.upgrade_config import wall_cost_cap
from cocbot.upgrade_danger import shared_danger
from cocbot.upgrade_layout import UpgradeLayout, load_layout
from cocbot.upgrade_menu_run import KEPT_WHEN_LOCKED, MenuScheduler, make_menu_scheduler
from cocbot.upgrade_result import MenuLocked, MenuResult
from cocbot.upgrade_storage import storage_problem
from cocbot.upgrade_vision import confirm_icon_exists
from cocbot.village import VillageLayout, load_village_layout, read_resources
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

UpgradeStarter = Callable[[Device], UpgradeResult]
DialogCloser = Callable[[Device], bool]

# Skipped calls in a row that sent wheel turns and no wall tap before upgrading stops.
MAX_IDLE_ZOOMS = 3


class Upgrader(WallBackoff):
    """One instance lives for the whole run."""

    def __init__(
        self,
        config: Config,
        start_upgrade: UpgradeStarter,
        classifier: ScreenClassifier,
        *,
        cost_cap: int | None,
        close_dialog: DialogCloser | None = None,
        menu: MenuScheduler | None = None,
    ) -> None:
        self._cfg = config.upgrade
        self._farm = config.farm
        self._settle_s = config.village.settle_s
        self._start = start_upgrade
        self._classifier = classifier
        self._cost_cap = cost_cap
        self._close_dialog = close_dialog
        # When each call started, and when each call that sent the confirm started.
        self.started: list[float] = []
        self.upgraded: list[float] = []
        self.results: list[UpgradeResult] = []
        self.stopped: str | None = None
        # A stop of the wall path that ends the menu too (``upgrade_danger``).
        self.danger: str | None = None
        # Skipped calls in a row that turned the wheel and tapped no wall.
        self.idle_zooms = 0
        self._init_backoff()
        self._waiting: str | None = None
        # The builder menu (None: off, the wall path exactly as without it).
        self.menu = menu
        self._menu_waiting: str | None = None

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    def handle(self, ctx: TickContext) -> None:
        if self.menu is not None and self._menu_step(ctx):
            return
        why = self.not_now(ctx)
        if why is not None:
            if why != self._waiting:
                log.info(format_event("upgrade_wait", why=why))
            self._waiting = why
            return
        self._waiting = None
        self._upgrade(ctx)

    def not_now(self, ctx: TickContext) -> str | None:
        """Why no upgrade starts in this tick; None when one is due."""
        why = self._common(ctx)
        if why is not None:
            return why
        if self.stopped is not None:
            return "stopped"
        assert self._cost_cap is not None
        cfg = self._cfg
        if len(self.upgraded) >= cfg.max_upgrades:
            return "run_limit"
        if sum(1 for at in self.upgraded if ctx.now - at < HOUR_S) >= cfg.max_upgrades_per_hour:
            return "hour_limit"
        if self.started and ctx.now - self.started[-1] < cfg.min_interval_s:
            return "interval"
        if self.started and ctx.now - self.started[-1] < self.backoff_s():
            return self.backoff_reason()
        return self._storage_wait(ctx)

    def _common(self, ctx: TickContext) -> str | None:
        """The gates of the wall path and the menu alike."""
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self.danger is not None or (self.menu is not None and self.menu.danger is not None):
            return "stopped"
        if self._cost_cap is None:
            return "town_hall_unset"
        return None

    def _menu_step(self, ctx: TickContext) -> bool:
        """A menu call when one is due; True when it used the tick (no wall call now)."""
        assert self.menu is not None
        why = self._common(ctx)
        if why is None:
            why = self.menu.not_now(ctx)
        if why is not None:
            if why != self._menu_waiting:
                log.info(format_event("menu_wait", why=why))
            self._menu_waiting = why
            return False
        self._menu_waiting = None
        self.menu.walls = self._wall_room(ctx)
        try:
            result = self.menu.step(ctx)
        except MenuLocked as exc:
            # The lock ended the call (the menu goes on after the unlock); a confirm that
            # went out before it still counts.
            self._menu_paid(ctx, exc.result)
            raise
        self._menu_paid(ctx, result)
        if not result.taps:
            # No input sent: the tick's frame still holds, the walls may run on it; not when
            # the menu found the game away from the village (that frame is stale now).
            done = (UpgradeStatus.NOTHING_ELIGIBLE, UpgradeStatus.SKIPPED)
            return result.away or result.status not in done
        # Input was sent: the next tick classifies and settles again before any wall call.
        if not self._at_village(ctx, "the menu call") and self.menu.stopped is None:
            # The menu's input left the village (a placement may be open): both stop.
            self.menu.stop(f"after its call: {self.stopped}")
        return True

    def _menu_paid(self, ctx: TickContext, result: MenuResult) -> None:
        if "menu_confirm" not in result.taps:
            return
        if result.kind == "wall":
            self.upgraded.append(ctx.now)
        self.free_builders = result.builders
        # Something was paid (or may have been): the counters are stale.
        ctx.state.resources = replace(ctx.state.resources, **dict.fromkeys(STORAGE_NAMES, None))
        ctx.state.resources_at = ctx.now

    def _wall_room(self, ctx: TickContext) -> bool:
        """The wall limits of the run and of the hour leave room for one more wall."""
        cfg = self._cfg
        hour = sum(1 for at in self.upgraded if ctx.now - at < HOUR_S)
        return len(self.upgraded) < cfg.max_upgrades and hour < cfg.max_upgrades_per_hour

    def _at_village(self, ctx: TickContext, what: str) -> bool:
        """Whether a fresh frame shows the village; stops upgrading when not.
        ``SessionLocked`` instead when the session is locked now (nothing stops)."""
        try:
            screen = self._classifier.classify(ctx.device.screenshot()).screen
        except SessionLocked:
            self._locked(ctx, f"the frame after {what}")
            raise
        except BotError as exc:
            why = f"the village could not be verified: {' '.join(str(exc).split())}"
            self._lock_check(ctx, why)
            self._stop(why)
            return False
        if screen is not Screen.VILLAGE:
            why = f"the screen after {what} is {screen.value}, not the village"
            self._lock_check(ctx, why)
            self._stop(why)
            return False
        return True

    def _lock_check(self, ctx: TickContext, why: str) -> None:
        """Raise ``SessionLocked`` for a failure while the session is locked now (a tap
        the game swallowed as Windows locked): upgrading goes on after the unlock."""
        if session_locked(ctx.device):
            self._locked(ctx, why)
            raise SessionLocked(f"the Windows session is locked: {why}")

    def _locked(self, ctx: TickContext, why: str) -> None:
        # Whatever was spent before the lock, the counters are confirmed afresh.
        ctx.state.resources = replace(ctx.state.resources, **dict.fromkeys(STORAGE_NAMES, None))
        ctx.state.resources_at = ctx.now
        log.warning(format_event("upgrade_interrupted", reason="session_locked", why=why))

    def _storage_wait(self, ctx: TickContext) -> str | None:
        """None when a configured resource is known, full and at least the cost cap;
        else the wait reason of the resource that came closest."""
        assert self._cost_cap is not None
        reasons = set()
        for name in self._cfg.resources:
            value = getattr(ctx.state.resources, name)
            if value is None:
                reasons.add("resources_unknown")
                continue
            why = storage_problem(name, value, self._farm, self._cost_cap)
            if not why:
                return None
            reasons.add("below_cost_cap" if "cost cap" in why else "not_full")
        for reason in ("below_cost_cap", "not_full"):
            if reason in reasons:
                return reason
        return "resources_unknown"

    def _upgrade(self, ctx: TickContext) -> None:
        self.started.append(ctx.now)
        log.info(format_event("upgrade_call", number=len(self.started)))
        # The upgrade spends a storage: the values from before are stale until confirmed
        # again.
        ctx.state.resources = replace(ctx.state.resources, **dict.fromkeys(STORAGE_NAMES, None))
        ctx.state.resources_at = ctx.now
        try:
            result = self._start(ctx.device)
        except SessionLocked:
            # Not a failure of upgrading: it goes on after the unlock.
            log.warning(format_event("upgrade_interrupted", reason="session_locked"))
            raise
        except BotError as exc:
            self._stop(f"the upgrade failed: {' '.join(str(exc).split())}")
            self.danger = shared_danger(exc)
            raise
        except BaseException:
            self._stop("the upgrade was interrupted")
            raise
        self.results.append(result)
        if "confirm" in result.taps:
            self.upgraded.append(ctx.now)
        kept = retry_later(result, ctx.device, self._classifier)
        if kept is not None:
            # Nothing was sent and the game is only away: the next tick classifies.
            self.results[-1] = kept
            return
        if result.status is UpgradeStatus.DRY_RUN:
            self.stopped = "dry run"
            log.info(format_event("upgrade_dry_run_done") + " - no more upgrades in this run")
            return
        if result.status not in GOES_ON:
            why = f"upgrade status {result.status.value}: {result.reason or '-'}"
            if result.status not in KEPT_WHEN_LOCKED:
                self._lock_check(ctx, why)
            self._stop(why)
            return
        if not self._count_no_button(result):
            return
        self._count_maxed(result)
        if "wall" in result.taps:
            self.idle_zooms = 0
        elif "zoom" in result.taps:
            self.idle_zooms += 1
            if self.idle_zooms >= MAX_IDLE_ZOOMS:
                self._stop(
                    f"{self.idle_zooms} calls in a row turned the wheel and tapped no wall"
                    f" (last: {result.reason or '-'})"
                )
                return
        self._at_village(ctx, "the upgrade")

    def handle_dialog(self, ctx: TickContext) -> None:
        """Handler of ``upgrade_dialog`` in ``cocbot run --upgrade``: close it (budgeted)."""
        if self._close_dialog is None or ctx.classification.screen is not Screen.UPGRADE_DIALOG:
            return
        try:
            closed = self._close_dialog(ctx.device)
        except SessionLocked:
            raise
        except BotError as exc:
            log.warning(format_event("upgrade_dialog_left", why=" ".join(str(exc).split())))
            return
        log.info(format_event("upgrade_dialog_closed" if closed else "upgrade_dialog_left"))

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("upgrade_stopped") + f" - {why}; no more upgrades in this run")


def village_layout(config: Config, templates_dir: Path = TEMPLATES_DIR) -> VillageLayout:
    layout = load_village_layout(config.village.layout_file, templates_dir, config.size)
    if layout is None:
        raise VisionError(f"the village layout does not fit {config.size} frames: no upgrades")
    return layout


def warn_missing_confirm_icons(resources: tuple[str, ...]) -> None:
    """Once at the start: a configured resource whose confirm icon template is missing
    can never pay (its dialog check ``confirm_icon`` fails)."""
    for name in resources:
        if not confirm_icon_exists(name):
            log.warning(
                format_event("upgrade_confirm_icon_missing", resource=name)
                + f" - every {name} dialog is closed unconfirmed until its confirm icon"
                " template is cut from a capture"
            )


def capture_saver(directory: Path) -> Callable[[Frame, str], None]:
    def save(frame: Frame, label: str) -> None:
        try:
            path = save_png(frame, directory, label, datetime.now(UTC))
        except OSError as exc:
            log.warning(format_event("upgrade_capture_failed", error=str(exc)))
            return
        log.info(format_event("upgrade_capture", path=str(path)))

    return save


@dataclass(frozen=True)
class UpgradeFiles:
    """Everything a call of the routine loads from files, checked once."""

    village: VillageLayout
    layout: UpgradeLayout
    cost_cap: int | None


def load_upgrade_files(config: Config, templates_dir: Path = TEMPLATES_DIR) -> UpgradeFiles:
    village = village_layout(config, templates_dir)
    layout = load_layout(
        config.upgrade.layout_file,
        templates_dir,
        village.collect.safe_region,
        village.collect.exclusions,
        config.upgrade.resources,
    )
    th = config.upgrade.town_hall_level
    return UpgradeFiles(village, layout, wall_cost_cap(th) if th else None)


def make_upgrade(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    files: UpgradeFiles,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    cursor: WallCursor | None = None,
    wall: str | None = None,
    resource: str | None = None,
    free_builders: int | None = None,
) -> Upgrade:
    """One call of the routine (``resource``: forced instead of chosen; ``free_builders``:
    at most this many free builders, the menu's count after a purchase)."""
    counters = files.village.counters
    last: list[tuple[Frame, dict[str, int | None]]] = []

    def read_storage(frame: Frame, name: str) -> int | None:
        # One read of the counters per frame serves every resource asked of it.
        if not last or last[0][0] is not frame:
            last[:] = [(frame, read_resources(frame, counters))]
        return last[0][1].get(name)

    return Upgrade(
        config.upgrade,
        config.farm,
        files.layout,
        files.village.collect,
        classifier,
        device,
        read_storage=read_storage,
        cost_cap=files.cost_cap,
        sleep=sleep,
        clock=clock,
        cursor=cursor,
        wall=wall,
        capture=capture_saver(config.capture.dir),
        resource=resource,
        free_builders=free_builders,
    )


def make_upgrader(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    templates_dir: Path = TEMPLATES_DIR,
) -> Upgrader:
    """For ``cocbot run --upgrade``: every file is loaded and checked before the run."""
    files = load_upgrade_files(config, templates_dir)
    warn_missing_confirm_icons(config.upgrade.resources)
    menu = make_menu_scheduler(
        config,
        classifier,
        files,
        sleep=sleep,
        clock=clock,
        capture=capture_saver(config.capture.dir),
    )
    cursor = WallCursor(tuple(wall.name for wall in files.layout.walls))
    closes: list[bool] = []

    def start(device: Device) -> UpgradeResult:
        upgrade = make_upgrade(
            config,
            classifier,
            device,
            files,
            sleep=sleep,
            clock=clock,
            cursor=cursor,
            free_builders=upgrader.take_free_builders(),
        )
        return upgrade.run()

    def close(device: Device) -> bool:
        # The budget of the dialog's X outside a call: once per run.
        if closes:
            return False
        tapper = make_upgrade(config, classifier, device, files, clock=clock).tapper
        sent = tapper.dialog_close().sent
        if sent:
            closes.append(True)
        return sent

    upgrader = Upgrader(
        config, start, classifier, cost_cap=files.cost_cap, close_dialog=close, menu=menu
    )
    return upgrader
