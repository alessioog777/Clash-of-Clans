"""Screen handlers of the supervisor and what keeps them from tapping too much."""

import logging
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from cocbot import left_open
from cocbot.config import Config
from cocbot.device import Device, require_swipe, require_wheel, sends_input
from cocbot.dialog_restart import DIALOG_SCREENS
from cocbot.farm_config import STORAGE_NAMES
from cocbot.geometry import Frame, Point, Size, require_point
from cocbot.state import Screen
from cocbot.stray_window import StrayWindow
from cocbot.supervisor import (
    Handler,
    HandlerRegistry,
    TickContext,
    format_event,
    handle_unknown,
)
from cocbot.village import VillageRoutine, load_village_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.supervisor")

# An unknown system dialog is reported at most this often, in seconds.
SYSTEM_DIALOG_LOG_INTERVAL_S = 60.0
# A chest that waits at the start of the game (live 26.12., event "Treasure Hunt"): the
# point of each screen, free to tap, and the seconds between two taps.
CHEST_POINTS = {
    Screen.BONUS_CHEST: Point(590, 400),
    Screen.CHEST_REWARD: Point(600, 628),
    Screen.CARD_PACK: Point(590, 400),
    Screen.SEASON_BANK: Point(590, 400),
    Screen.EVENT_TALK: Point(410, 520),
}
CHEST_FRAME = Size(1200, 750)
CHEST_INTERVAL_S = 3.0


class UpgradeHook(Protocol):
    """What ``build_registry`` needs of ``upgrade_run.Upgrader``."""

    def wrap(self, village: Handler) -> Handler: ...

    def handle_dialog(self, ctx: TickContext) -> None: ...


class TapLimiter:
    """Allows one action per key every ``min_interval_s`` seconds.

    A screen that is recognised by mistake can therefore not cause a storm of taps.
    """

    def __init__(self, min_interval_s: float) -> None:
        if not min_interval_s > 0:
            raise ValueError("min_interval_s must be positive")
        self._min_interval_s = float(min_interval_s)
        self._last: dict[str, float] = {}

    def allow(self, key: str, now: float) -> bool:
        """Whether ``key`` may act at time ``now``; a True answer is recorded."""
        last = self._last.get(key)
        if last is not None and now - last < self._min_interval_s:
            return False
        self._last[key] = float(now)
        return True


class DryRunDevice:
    """``Device`` wrapper that sees everything and touches nothing.

    Screenshots pass through; taps, swipes and wheel turns are validated and logged,
    never sent.
    """

    # What ``cocbot.device.sends_input`` looks at.
    dry_run = True

    def __init__(self, inner: Device) -> None:
        self._inner = inner
        self.size = inner.size

    def __getattr__(self, name: str) -> object:
        # Backend specific extras (for example the adb client) stay reachable.
        return getattr(self._inner, name)

    def screenshot(self) -> Frame:
        return self._inner.screenshot()

    def tap(self, point: Point) -> None:
        require_point(point, self.size)
        log.info(format_event("dry_tap", x=point.x, y=point.y))

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        require_swipe(start, end, duration_ms, self.size)
        log.info(
            format_event(
                "dry_swipe", x1=start.x, y1=start.y, x2=end.x, y2=end.y, duration_ms=duration_ms
            )
        )

    def wheel(self, point: Point, notches: int) -> None:
        require_wheel(point, notches, self.size)
        log.info(format_event("dry_wheel", x=point.x, y=point.y, notches=notches))


class DryRunSession:
    """Session wrapper for ``cocbot run --dry-run``: every device it hands out is dry.

    Starting passes through (a dry run needs a game to look at); stopping is only logged.
    The supervisor of a dry run does not carry out recovery actions in the first place.
    """

    def __init__(self, inner: object) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def start(self) -> object:
        return self._inner.start()

    def stop(self) -> None:
        log.info(format_event("dry_stop"))

    def connect(self) -> DryRunDevice:
        return DryRunDevice(self._inner.connect())


def handle_loading(ctx: TickContext) -> None:
    """The loading screen passes by itself; the watchdog owns the timeout."""
    log.debug(format_event("loading", age_s=ctx.state.screen_age(ctx.now)))


def make_system_dialog_handler(
    interval_s: float = SYSTEM_DIALOG_LOG_INTERVAL_S,
) -> Handler:
    """Handler for a dialog the bot does not know: never tap, report now and then."""
    limiter = TapLimiter(interval_s)

    def handle_system_dialog(ctx: TickContext) -> None:
        if limiter.allow("system_dialog", ctx.now):
            log.warning(format_event("system_dialog", age_s=ctx.state.screen_age(ctx.now)))

    return handle_system_dialog


def make_dialog_tap_handler(
    screen: Screen, limiter: TapLimiter, again: ScreenClassifier | None = None
) -> Handler:
    """Handler that taps the one button of a known dialog, at most once per cooldown.

    ``again``: looks at a fresh frame right before the tap, which must show the same screen,
    and taps where the button is there."""
    screen = Screen(screen)

    def handle_dialog(ctx: TickContext) -> None:
        tap = ctx.classification.tap
        if tap is None or ctx.classification.screen is not screen:
            log.debug(format_event("dialog_without_tap", screen=screen.value))
            return
        if not limiter.allow(screen.value, ctx.now):
            log.debug(
                format_event(
                    "dialog_tap_cooldown", screen=screen.value, age_s=ctx.state.screen_age(ctx.now)
                )
            )
            return
        if again is not None:
            now = again.classify(ctx.device.screenshot())
            if now.screen is not screen or now.tap is None:
                log.info(format_event("dialog_gone", screen=screen.value, now=now.screen.value))
                return
            tap = now.tap
        ctx.device.tap(tap)
        ctx.state.note_dialog_tap(ctx.now)  # a dialog that stays gets the game restarted
        if sends_input(ctx.device):
            log.info(format_event("dialog_tap", screen=screen.value, x=tap.x, y=tap.y))

    return handle_dialog


def make_chest_handler(limiter: TapLimiter) -> Handler:
    """Handler that opens a chest nobody waits for and closes what it held."""

    def handle_chest(ctx: TickContext) -> None:
        point = CHEST_POINTS.get(ctx.classification.screen)
        if point is None or ctx.device.size != CHEST_FRAME or not limiter.allow("chest", ctx.now):
            return
        ctx.device.tap(point)
        if sends_input(ctx.device):
            log.info(format_event("chest_tap", screen=ctx.classification.screen.value))

    return handle_chest


def handle_village_without_layout(ctx: TickContext) -> None:
    """Village handler for a frame size without a village layout: wait."""
    log.debug(format_event("village_idle", age_s=ctx.state.screen_age(ctx.now)))


def needed_counters(config: Config, *, farm: bool, upgrade: bool) -> tuple[str, ...]:
    """The counters a routine of this run waits for: the farm the storages with a
    configured capacity, the upgrade gold. ``hud_zoom.HudZoom`` zooms out for them."""
    names = [n for n in STORAGE_NAMES if farm and config.farm.capacity(n) > 0]
    if upgrade and "gold" not in names:
        names.insert(0, "gold")
    return tuple(names)


def build_registry(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    templates_dir: Path = TEMPLATES_DIR,
    farm: Callable[[Handler], Handler] | None = None,
    upgrade: UpgradeHook | None = None,
    closers: Mapping[Screen, Handler] | None = None,
    army: Callable[[Handler], Handler] | None = None,
) -> HandlerRegistry:
    """The handlers of ``cocbot run``: one per screen the bot acts on or waits at.

    ``farm`` (``cocbot run --attack``, see ``farm.make_farm``) wraps the village handler;
    ``upgrade`` (``cocbot run --upgrade``, see ``upgrade_run.make_upgrader``) wraps it
    inside the farm (chores, upgrade, attack) and closes a stray upgrade dialog. Without it
    nothing acts on ``upgrade_dialog``. ``closers`` (``upgrade_menu_close.StrayCloser``)
    close a stray builder menu, placement or town-hall popup; without them nothing acts on
    those screens. ``army`` (``cocbot run --army``, ``army_run.ArmyRoutine.wrap``) wraps
    the village handler after the upgrade: chores, upgrade, army, attack.
    """
    registry = HandlerRegistry()
    closers = dict(closers or {})
    # A closer for the unknown screen (equipment's tidy) wraps handle_unknown itself.
    unknown = closers.pop(Screen.UNKNOWN, handle_unknown)
    stray = StrayWindow(unknown, config.supervisor.tap_cooldown_s)
    registry.register(Screen.UNKNOWN, stray.handle)
    registry.register(Screen.LOADING, handle_loading)
    registry.register(Screen.SYSTEM_DIALOG, make_system_dialog_handler())
    limiter = TapLimiter(config.supervisor.tap_cooldown_s)
    for screen in DIALOG_SCREENS:
        # Where this one has its button the village behind it has "Attack!".
        again = classifier if screen is Screen.ATTACKED else None
        registry.register(screen, make_dialog_tap_handler(screen, limiter, again))
    chest = make_chest_handler(TapLimiter(CHEST_INTERVAL_S))
    for screen in CHEST_POINTS:
        registry.register(screen, chest)
    layout = load_village_layout(config.village.layout_file, templates_dir, config.size)
    village: Handler = handle_village_without_layout
    if layout is not None:
        needed = needed_counters(config, farm=farm is not None, upgrade=upgrade is not None)
        village = VillageRoutine(config.village, layout, classifier, sleep=sleep, needed=needed).run
    if upgrade is not None:
        village = upgrade.wrap(village)
        registry.register(Screen.UPGRADE_DIALOG, upgrade.handle_dialog)
    if army is not None:
        village = army(village)
    registry.register(Screen.VILLAGE, village if farm is None else farm(village))
    if config.size == left_open.FRAME:
        still = left_open.LeftOpen(classifier, config.supervisor.tap_cooldown_s)
        for screen in left_open.CLOSE_AT:
            registry.register(screen, still.handle)
    for screen, handler in closers.items():
        registry.register(screen, handler)
    return registry
