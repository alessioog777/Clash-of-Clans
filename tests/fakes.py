"""Test doubles and synthetic image helpers. Nothing here starts a process."""

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from cocbot.device import TapMethod
from cocbot.geometry import Frame, Point, Size
from cocbot.proc import CommandResult
from cocbot.screencap import encode_png

REAL_LIST2_LINE = b"0,LDPlayer,0,0,0,-1,-1,1080,2272,420\r\n"


@dataclass
class _Response:
    stdout: bytes
    stderr: bytes
    returncode: int
    raises: BaseException | None
    repeat: bool


class FakeRunner:
    """Scripted replacement for ``run_command``.

    Responses are queued per exact argv. A command that was not scripted, or whose queue
    is used up, raises ``AssertionError``: this proves that no stray command is issued.
    """

    def __init__(self) -> None:
        self._queues: dict[tuple[str, ...], deque[_Response]] = {}
        self.calls: list[tuple[str, ...]] = []
        self.timeouts: list[float] = []

    def script(
        self,
        argv: Sequence[str],
        *,
        stdout: bytes = b"",
        stderr: bytes = b"",
        returncode: int = 0,
        raises: BaseException | None = None,
        repeat: bool = False,
    ) -> None:
        key = tuple(str(item) for item in argv)
        self._queues.setdefault(key, deque()).append(
            _Response(stdout, stderr, returncode, raises, repeat)
        )

    def __call__(self, argv: Sequence[str], timeout_s: float) -> CommandResult:
        key = tuple(str(item) for item in argv)
        queue = self._queues.get(key)
        if not queue:
            raise AssertionError(f"unscripted command: {list(key)}")
        self.calls.append(key)
        self.timeouts.append(timeout_s)
        response = queue[0]
        if not (response.repeat and len(queue) == 1):
            queue.popleft()
        if response.raises is not None:
            raise response.raises
        return CommandResult(key, response.returncode, response.stdout, response.stderr, 0.0)

    def count(self, *prefix: str) -> int:
        """Number of recorded calls whose argv starts with ``prefix``."""
        return sum(1 for call in self.calls if call[: len(prefix)] == prefix)


class FakeDevice:
    """In-memory ``Device``: serves frames in order (the last one repeats).

    An item of ``frames`` may be an exception, which ``screenshot`` raises instead.
    """

    def __init__(self, frames: Sequence[Frame | BaseException], size: Size) -> None:
        if not frames:
            raise ValueError("FakeDevice needs at least one frame")
        self._frames = list(frames)
        self._next = 0
        self.size = size
        self.actions: list[tuple] = []
        self.tap_methods: list[tuple[Point, TapMethod]] = []

    def screenshot(self) -> Frame:
        frame = self._frames[min(self._next, len(self._frames) - 1)]
        self._next += 1
        self.actions.append(("screenshot",))
        if isinstance(frame, BaseException):
            raise frame
        return frame.copy()

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))

    def tap_with_method(self, point: Point, method: TapMethod) -> None:
        self.tap_methods.append((point, method))
        self.tap(point)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", point, notches))


def _scripted(items: list, position: int):
    """Item ``position`` of a script whose last item repeats; exceptions are raised."""
    item = items[min(position, len(items) - 1)]
    if isinstance(item, BaseException):
        raise item
    return item


class FakeGame:
    """In-memory ``GameApp``. ``foreground`` is one answer or a script (the last repeats)."""

    def __init__(
        self,
        package: str = "com.example.game",
        *,
        installed: bool = True,
        foreground: bool | BaseException | Sequence[bool | BaseException] = True,
    ) -> None:
        self.package = package
        self.installed = installed
        self._foreground = (
            list(foreground) if isinstance(foreground, list | tuple) else [foreground]
        )
        self._next = 0
        self.calls: list[str] = []
        self.launch_error: BaseException | None = None
        # One entry per restart() call: an exception to raise or None for success.
        self.restart_errors: deque[BaseException | None] = deque()
        # With a clock, restart() takes this long (also when it fails).
        self.clock: FakeClock | None = None
        self.restart_s = 0.0

    def is_installed(self) -> bool:
        self.calls.append("is_installed")
        return self.installed

    def is_running(self) -> bool:
        self.calls.append("is_running")
        return True

    def is_foreground(self) -> bool:
        self.calls.append("is_foreground")
        position = self._next
        self._next += 1
        return _scripted(self._foreground, position)

    def launch(self) -> None:
        self.calls.append("launch")
        if self.launch_error is not None:
            raise self.launch_error

    def force_stop(self) -> None:
        self.calls.append("force_stop")

    def restart(self) -> None:
        self.calls.append("restart")
        if self.clock is not None:
            self.clock.advance(self.restart_s)
        error = self.restart_errors.popleft() if self.restart_errors else None
        if error is not None:
            raise error

    def count(self, name: str) -> int:
        return self.calls.count(name)


class FakeSession:
    """In-memory emulator control. ``connect`` serves devices or raises (the last repeats)."""

    def __init__(self, connects: Sequence[object]) -> None:
        if not connects:
            raise ValueError("FakeSession needs at least one connect result")
        self._connects = list(connects)
        self._next = 0
        self.calls: list[str] = []
        self.serial = "emulator-5556"
        self.start_error: BaseException | None = None
        self.stop_error: BaseException | None = None

    def start(self) -> object:
        self.calls.append("start")
        if self.start_error is not None:
            raise self.start_error
        return None

    def stop(self) -> None:
        self.calls.append("stop")
        if self.stop_error is not None:
            raise self.stop_error

    def connect(self):
        self.calls.append("connect")
        position = self._next
        self._next += 1
        return _scripted(self._connects, position)


class FakeClock:
    """Monotonic clock that only advances when ``sleep`` is called."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        """Let time pass without recording a sleep (work that takes time)."""
        self.now += seconds


GAME_TITLE = "Clash of Clans - Sample Player"
CLOSED_TITLE = "Google Play Games"
MAXIMIZED_CLIENT = Size(1715, 1072)


@dataclass
class FakeWindow:
    """One top-level window of ``FakeWindowApi``. ``client`` is the un-maximized size."""

    hwnd: int = 0x5A0
    class_name: str = "CROSVM_1"
    title: str = GAME_TITLE
    visible: bool = True
    minimized: bool = False
    maximized: bool = False
    restore_to_maximized: bool = False
    client: Size = Size(1200, 750)
    surface: Size | None = Size(1200, 750)
    surface_handle: int = 0x5A1
    surface_offset: Point = Point(0, 0)


class FakeWindowApi:
    """In-memory ``WindowApi``. Every call is recorded in ``calls`` as a tuple.

    ``frames`` is a script like the one of ``FakeDevice`` (the last item repeats, an
    exception is raised); without a script every capture is a new noise frame.
    """

    def __init__(self, windows: Sequence[FakeWindow] = ()) -> None:
        self.windows = list(windows)
        self.frames: list[Frame | BaseException] = []
        self.calls: list[tuple] = []
        # What Google Play Games makes of a requested client size (default: the same).
        self.surface_for: Callable[[Size], Size] = lambda size: size
        self.close_ignored = False
        self.resize_ignored = False
        self.restore_ignored = False
        self._captures = 0
        self._hidden_finds: int | None = None
        self._appearing: FakeWindow | None = None

    def appear_after(self, finds: int, window: FakeWindow | None = None) -> None:
        """Hide ``window`` (default: the first) for the next ``finds`` ``find_windows`` calls.

        Afterwards it is visible again under the game title, as after a launch.
        """
        self._appearing = window if window is not None else self.windows[0]
        self._appearing.visible = False
        self._hidden_finds = finds

    def _get(self, hwnd: int) -> FakeWindow:
        for window in self.windows:
            if window.hwnd == hwnd:
                return window
        raise AssertionError(f"unknown window handle {hwnd}")

    def count(self, name: str) -> int:
        return sum(1 for call in self.calls if call[0] == name)

    def posted(self) -> list[tuple]:
        """The recorded input and close messages, in order."""
        names = (
            "set_cursor",
            "mouse_activate",
            "mouse_move",
            "mouse_down",
            "mouse_up",
            "mouse_wheel",
            "close",
        )
        return [call for call in self.calls if call[0] in names]

    def find_windows(self, class_prefix: str, title_prefix: str) -> list[int]:
        self.calls.append(("find_windows", class_prefix, title_prefix))
        if self._hidden_finds is not None and self._appearing is not None:
            if self._hidden_finds == 0:
                self._appearing.visible = True
                self._appearing.title = GAME_TITLE
                self._hidden_finds = None
            else:
                self._hidden_finds -= 1
        return [
            window.hwnd
            for window in self.windows
            if window.visible
            and window.class_name.startswith(class_prefix)
            and window.title.startswith(title_prefix)
        ]

    def is_minimized(self, hwnd: int) -> bool:
        return self._get(hwnd).minimized

    def is_maximized(self, hwnd: int) -> bool:
        window = self._get(hwnd)
        return window.maximized and not window.minimized

    def client_size(self, hwnd: int) -> Size:
        window = self._get(hwnd)
        if window.minimized:
            return Size(0, 0)
        return MAXIMIZED_CLIENT if window.maximized else window.client

    def surface_hwnd(self, hwnd: int) -> int | None:
        window = self._get(hwnd)
        if window.surface is None or window.minimized:
            return None
        return window.surface_handle

    def surface_size(self, hwnd: int) -> Size | None:
        window = self._get(hwnd)
        if window.surface is None or window.minimized:
            return None
        return MAXIMIZED_CLIENT if window.maximized else window.surface

    def to_child_point(self, hwnd: int, child: int, point: Point) -> Point:
        window = self._get(hwnd)
        assert child == window.surface_handle
        return Point(point.x - window.surface_offset.x, point.y - window.surface_offset.y)

    def show_no_activate(self, hwnd: int) -> None:
        self.calls.append(("show_no_activate", hwnd))
        window = self._get(hwnd)
        if self.restore_ignored:
            return
        if window.minimized:
            window.minimized = False
            window.maximized = window.restore_to_maximized
        elif window.maximized:
            window.maximized = False

    def resize_client(self, hwnd: int, size: Size) -> None:
        self.calls.append(("resize_client", hwnd, size))
        window = self._get(hwnd)
        if self.resize_ignored:
            return
        window.client = size
        if window.surface is not None:
            window.surface = self.surface_for(size)

    def capture_client(self, hwnd: int) -> Frame:
        self.calls.append(("capture_client", hwnd))
        position = self._captures
        self._captures += 1
        if self.frames:
            frame = _scripted(self.frames, position)
            return frame.copy()
        return make_frame(self.client_size(hwnd), seed=5000 + position)

    def set_cursor(self, hwnd: int, message: int) -> None:
        self.calls.append(("set_cursor", hwnd, message))

    def mouse_activate(self, hwnd: int, top_hwnd: int) -> None:
        self.calls.append(("mouse_activate", hwnd, top_hwnd))

    def mouse_move(self, hwnd: int, point: Point, *, pressed: bool) -> None:
        self.calls.append(("mouse_move", hwnd, point, pressed))

    def mouse_down(self, hwnd: int, point: Point) -> None:
        self.calls.append(("mouse_down", hwnd, point))

    def mouse_up(self, hwnd: int, point: Point) -> None:
        self.calls.append(("mouse_up", hwnd, point))

    def mouse_wheel(self, hwnd: int, point: Point, delta: int) -> None:
        self.calls.append(("mouse_wheel", hwnd, point, delta))

    def close(self, hwnd: int) -> None:
        self.calls.append(("close", hwnd))
        if self.close_ignored:
            return
        window = self._get(hwnd)
        window.visible = False
        window.title = CLOSED_TITLE


def list2_line(
    index: int,
    name: str,
    *,
    running: bool = False,
    booted: bool = False,
    width: int = 1280,
    height: int = 720,
    dpi: int = 240,
) -> bytes:
    """One ``ldconsole list2`` line in the real format."""
    running = running or booted
    pid, vbox_pid = (4000 + index, 5000 + index) if running else (-1, -1)
    hwnd = 65536 + index if running else 0
    started = 1 if booted else 0
    fields = (index, name, hwnd, hwnd, started, pid, vbox_pid, width, height, dpi)
    return ",".join(str(field) for field in fields).encode() + b"\r\n"


def make_frame(size: Size, seed: int) -> Frame:
    """Reproducible noise frame (BGR, uint8)."""
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(size.height, size.width, 3), dtype=np.uint8)


def solid_frame(size: Size, bgr: tuple[int, int, int]) -> Frame:
    frame = np.empty((size.height, size.width, 3), dtype=np.uint8)
    frame[:, :] = bgr
    return frame


def textured_patch(w: int, h: int, seed: int) -> Frame:
    """Reproducible patch with a lot of structure, suitable as a template."""
    rng = np.random.default_rng(1000 + seed)
    return rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)


def paste(frame: Frame, patch: Frame, at: Point) -> Frame:
    """Return a copy of ``frame`` with ``patch`` placed with its top-left corner at ``at``."""
    result = frame.copy()
    height, width = patch.shape[:2]
    result[at.y : at.y + height, at.x : at.x + width] = patch
    return result


def png_bytes(frame: Frame) -> bytes:
    return encode_png(frame)
