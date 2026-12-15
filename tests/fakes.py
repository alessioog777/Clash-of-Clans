"""Test doubles and synthetic image helpers. Nothing here starts a process."""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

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

    def screenshot(self) -> Frame:
        frame = self._frames[min(self._next, len(self._frames) - 1)]
        self._next += 1
        self.actions.append(("screenshot",))
        if isinstance(frame, BaseException):
            raise frame
        return frame.copy()

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))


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
