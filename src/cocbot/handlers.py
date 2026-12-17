"""Screen handlers of the supervisor and what keeps them from tapping too much."""

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from cocbot.config import Config
from cocbot.device import (
    DIALOG_TAP_METHODS,
    Device,
    TapMethod,
    require_swipe,
    require_wheel,
    sends_input,
    tap_with_method,
)
from cocbot.geometry import Frame, Point, require_point
from cocbot.state import Screen
from cocbot.supervisor import (
    Handler,
    HandlerRegistry,
    TickContext,
    format_event,
    handle_unknown,
)
from cocbot.village import VillageRoutine, load_village_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier
from cocbot.watchdog import Symptom

log = logging.getLogger("cocbot.supervisor")

# An unknown system dialog is reported at most this often, in seconds.
SYSTEM_DIALOG_LOG_INTERVAL_S = 60.0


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

    def ready(self, key: str, now: float) -> bool:
        """Whether ``key`` is outside its cooldown at time ``now`` without recording an action."""
        last = self._last.get(key)
        return last is None or now - last >= self._min_interval_s

    def allow(self, key: str, now: float) -> bool:
        """Whether ``key`` may act at time ``now``; a True answer is recorded."""
        if not self.ready(key, now):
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

    def tap_with_method(self, point: Point, method: TapMethod) -> None:
        try:
            TapMethod(method)
        except ValueError as exc:
            raise ValueError(f"method must be a TapMethod, got {method!r}") from exc
        self.tap(point)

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
    screen: Screen, limiter: TapLimiter, *, max_dropped_taps: int = 0
) -> Handler:
    """Handler that taps the one button of a known dialog, at most once per cooldown.

    When an earlier tap had no effect and the same dialog stays on screen, the next tap
    rotates through ``DIALOG_TAP_METHODS``. Once ``max_dropped_taps`` real taps have been
    dropped without leaving the dialog (and ``max_dropped_taps > 0``), the handler asks
    the supervisor to escalate via the existing ``STUCK_SCREEN`` recovery path.
    """
    screen = Screen(screen)
    if type(max_dropped_taps) is not int or max_dropped_taps < 0:
        raise ValueError(
            f"max_dropped_taps must be a non-negative integer, got {max_dropped_taps!r}"
        )
    episode: tuple[float | None, float | None] | None = None
    attempts = 0

    def handle_dialog(ctx: TickContext) -> None:
        nonlocal episode, attempts
        tap = ctx.classification.tap
        if tap is None or ctx.classification.screen is not screen:
            log.debug(format_event("dialog_without_tap", screen=screen.value))
            return
        current = (ctx.state.screen_since, ctx.state.last_recovery_at)
        if current != episode:
            episode = current
            attempts = 0
        if not limiter.ready(screen.value, ctx.now):
            log.debug(
                format_event(
                    "dialog_tap_cooldown", screen=screen.value, age_s=ctx.state.screen_age(ctx.now)
                )
            )
            return
        real_input = sends_input(ctx.device)
        if max_dropped_taps > 0 and real_input and attempts >= max_dropped_taps:
            log.warning(
                format_event(
                    "dialog_tap_dropped",
                    screen=screen.value,
                    taps=attempts,
                    age_s=ctx.state.screen_age(ctx.now),
                )
            )
            ctx.state.escalate_symptom = Symptom.STUCK_SCREEN.value
            return
        limiter.allow(screen.value, ctx.now)
        method = DIALOG_TAP_METHODS[attempts % len(DIALOG_TAP_METHODS)]
        tap_with_method(ctx.device, tap, method)
        if real_input:
            attempts += 1
            log.info(
                format_event(
                    "dialog_tap",
                    screen=screen.value,
                    x=tap.x,
                    y=tap.y,
                    method=method.value,
                    attempt=attempts,
                )
            )

    return handle_dialog


def handle_village_without_layout(ctx: TickContext) -> None:
    """Village handler for a frame size without a village layout: wait."""
    log.debug(format_event("village_idle", age_s=ctx.state.screen_age(ctx.now)))


def build_registry(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    templates_dir: Path = TEMPLATES_DIR,
    farm: Callable[[Handler], Handler] | None = None,
    upgrade: UpgradeHook | None = None,
) -> HandlerRegistry:
    """The handlers of ``cocbot run``: one per screen the bot acts on or waits at.

    ``farm`` (``cocbot run --attack``, see ``farm.make_farm``) wraps the village handler;
    ``upgrade`` (``cocbot run --upgrade``, see ``upgrade_run.make_upgrader``) wraps it
    inside the farm (chores, upgrade, attack) and closes a stray upgrade dialog. Without it
    nothing acts on ``upgrade_dialog``.
    """
    registry = HandlerRegistry()
    registry.register(Screen.UNKNOWN, handle_unknown)
    registry.register(Screen.LOADING, handle_loading)
    registry.register(Screen.SYSTEM_DIALOG, make_system_dialog_handler())
    limiter = TapLimiter(config.supervisor.tap_cooldown_s)
    max_dropped = config.supervisor.max_dropped_dialog_taps
    for screen in (Screen.DISCONNECTED, Screen.POPUP):
        registry.register(
            screen, make_dialog_tap_handler(screen, limiter, max_dropped_taps=max_dropped)
        )
    layout = load_village_layout(config.village.layout_file, templates_dir, config.size)
    village: Handler = handle_village_without_layout
    if layout is not None:
        village = VillageRoutine(config.village, layout, classifier, sleep=sleep).run
    if upgrade is not None:
        village = upgrade.wrap(village)
        registry.register(Screen.UPGRADE_DIALOG, upgrade.handle_dialog)
    registry.register(Screen.VILLAGE, village if farm is None else farm(village))
    return registry
