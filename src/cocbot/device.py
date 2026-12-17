"""Screenshot and touch input for one Android device."""

import logging
import re
import time
from collections.abc import Callable
from enum import StrEnum
from typing import Protocol, runtime_checkable

from cocbot.adb import Adb
from cocbot.errors import BotError, InputError
from cocbot.geometry import Frame, Point, Size, require_point
from cocbot.screencap import decode_frame

log = logging.getLogger(__name__)

MIN_SWIPE_MS = 50
MAX_SWIPE_MS = 5000
# More notches than this in one call are a mistake: six zoom an enemy village out fully.
MAX_WHEEL_NOTCHES = 10
_PACKAGE_RE = re.compile(r"[A-Za-z0-9_.]+")


@runtime_checkable
class Device(Protocol):
    """What the rest of the bot needs from a device. Tests use a fake implementation."""

    size: Size

    def screenshot(self) -> Frame: ...

    def tap(self, point: Point) -> None: ...

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None: ...

    def wheel(self, point: Point, notches: int) -> None: ...


class TapMethod(StrEnum):
    """How a background click is delivered; dialog retries rotate through these."""

    # Standard move + down + up on the top-level window.
    STANDARD = "standard"
    # Full click message sequence (WM_SETCURSOR, WM_MOUSEMOVE, WM_MOUSEACTIVATE, down, up).
    FULL_CLICK = "full_click"
    # Full click sequence directed at the visible game surface child window (subWin),
    # preceded by a short approach move and held longer.
    SURFACE_CLICK = "surface_click"
    # Approach move + full click sequence + longer hold on the top-level window.
    APPROACH_HOLD = "approach_hold"


# Ordered methods tried by dialog handlers when an earlier tap had no effect.
DIALOG_TAP_METHODS: tuple[TapMethod, ...] = (
    TapMethod.FULL_CLICK,
    TapMethod.SURFACE_CLICK,
    TapMethod.APPROACH_HOLD,
)


def sends_input(device: object) -> bool:
    """False for a dry-run device, whose taps, swipes and wheel turns are logged instead
    of sent."""
    return not getattr(device, "dry_run", False)


def tap_with_method(device: Device, point: Point, method: TapMethod) -> None:
    """Send a tap using ``method`` if the device supports it, else fall back to ``device.tap``."""
    try:
        method = TapMethod(method)
    except ValueError as exc:
        raise ValueError(f"method must be a TapMethod, got {method!r}") from exc
    sender = getattr(device, "tap_with_method", None)
    if callable(sender):
        sender(point, method)
    else:
        device.tap(point)


def require_swipe(start: Point, end: Point, duration_ms: int, size: Size) -> None:
    """Raise ``InputError`` unless the swipe lies on the screen and has a sane duration."""
    require_point(start, size)
    require_point(end, size)
    if type(duration_ms) is not int or not MIN_SWIPE_MS <= duration_ms <= MAX_SWIPE_MS:
        raise InputError(
            f"swipe duration must be an integer between {MIN_SWIPE_MS} and {MAX_SWIPE_MS} ms, "
            f"got {duration_ms!r}"
        )


def require_wheel(point: Point, notches: int, size: Size) -> None:
    """Raise ``InputError`` unless the wheel turn is over the screen and of a sane size.

    ``notches`` counts wheel notches: negative turns the wheel towards the user (the game
    zooms out), positive away from the user (it zooms in).
    """
    require_point(point, size)
    if type(notches) is not int or notches == 0 or abs(notches) > MAX_WHEEL_NOTCHES:
        raise InputError(
            f"wheel notches must be a non-zero integer between -{MAX_WHEEL_NOTCHES} and "
            f"{MAX_WHEEL_NOTCHES}, got {notches!r}"
        )


class AdbDevice:
    """``Device`` implementation on top of adb. All validation happens before any process."""

    def __init__(
        self,
        adb: Adb,
        size: Size,
        *,
        screenshot_timeout_s: float,
        screenshot_retries: int,
        retry_backoff_s: float,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if adb.serial is None:
            raise ValueError("AdbDevice needs an adb client that is bound to a serial")
        if screenshot_retries < 0:
            raise ValueError("screenshot_retries must not be negative")
        self._adb = adb
        self.size = size
        self._screenshot_timeout_s = screenshot_timeout_s
        self._screenshot_retries = screenshot_retries
        self._retry_backoff_s = retry_backoff_s
        self._sleep = sleep

    @property
    def adb(self) -> Adb:
        """The adb client bound to this device."""
        return self._adb

    @property
    def serial(self) -> str:
        assert self._adb.serial is not None
        return self._adb.serial

    def screenshot(self) -> Frame:
        """Take one frame. Transient failures are retried, everything else is raised."""
        attempts = self._screenshot_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                raw = self._adb.exec_out("screencap", "-p", timeout_s=self._screenshot_timeout_s)
                return decode_frame(raw, self.size)
            except BotError as exc:
                if exc.transient is not True or attempt == attempts:
                    raise
                log.warning("screenshot attempt %d/%d failed: %s", attempt, attempts, exc)
                self._sleep(self._retry_backoff_s)
        raise AssertionError("unreachable")

    def tap(self, point: Point) -> None:
        """Tap exactly at ``point``. Never retried: the event may already be delivered."""
        require_point(point, self.size)
        self._adb.shell("input", "tap", str(point.x), str(point.y))

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        """Swipe from ``start`` to ``end``. Never retried."""
        require_swipe(start, end, duration_ms, self.size)
        self._adb.shell(
            "input", "swipe", str(start.x), str(start.y), str(end.x), str(end.y), str(duration_ms)
        )

    def wheel(self, point: Point, notches: int) -> None:
        """Not available: adb has no mouse wheel. Refused after the usual validation."""
        require_wheel(point, notches, self.size)
        raise InputError("the adb backend cannot turn a mouse wheel; use the window backend")

    def is_package_installed(self, package: str) -> bool:
        if not isinstance(package, str) or not _PACKAGE_RE.fullmatch(package):
            raise InputError(f"invalid package name: {package!r}")
        output = self._adb.shell("pm", "list", "packages", package)
        return any(line.strip() == f"package:{package}" for line in output.splitlines())
