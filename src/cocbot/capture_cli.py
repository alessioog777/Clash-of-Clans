"""The command ``cocbot capture``: frames on a fixed cadence, written in the background.

Three things kept the old loop well below the requested rate: it slept the full interval
after each shot, so the screenshot time and the PNG encoding (about 0.1 s for a 1200x750
frame) came on top of it; the PNG was encoded and written before the next shot; and the
file names had one-second resolution, so frames of the same second differed only by a
``_2``/``_3`` collision suffix. Now the shots are scheduled on a fixed cadence (the sleep is
the interval minus the time already spent), encoding and writing run on one background
thread, and each name carries milliseconds and the shot number.
"""

import argparse
import logging
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import InputError, ScreenshotError, WindowResizing, WrongResolutionError
from cocbot.screencap import require_label, save_png

log = logging.getLogger("cocbot.cli")

EXIT_CAPTURE_INCOMPLETE = 3
MIN_CAPTURE_INTERVAL_S = 0.2
MAX_CAPTURE_INTERVAL_S = 3600.0
MAX_CAPTURE_COUNT = 10000
# Frames waiting for the writer thread; when it falls further behind, the capture waits.
MAX_PENDING_WRITES = 4


def add_parser(commands: argparse._SubParsersAction) -> None:
    capture = commands.add_parser("capture", help="save screenshots periodically")
    capture.add_argument(
        "--interval", type=float, required=True, metavar="S", help="seconds between two shots"
    )
    capture.add_argument(
        "--count", type=int, required=True, metavar="N", help="number of screenshots"
    )
    capture.add_argument("--label", default="capture", help="file name label [a-z0-9_-]")
    capture.add_argument("--out", type=Path, metavar="DIR", help="output directory")


def _validate(args: argparse.Namespace) -> None:
    try:
        require_label(args.label)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    if not MIN_CAPTURE_INTERVAL_S <= args.interval <= MAX_CAPTURE_INTERVAL_S:  # rejects NaN
        raise InputError(
            f"--interval must be between {MIN_CAPTURE_INTERVAL_S:g} and "
            f"{MAX_CAPTURE_INTERVAL_S:g} seconds, got {args.interval}"
        )
    if not 1 <= args.count <= MAX_CAPTURE_COUNT:
        raise InputError(f"--count must be between 1 and {MAX_CAPTURE_COUNT}, got {args.count}")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def cmd_capture(
    args: argparse.Namespace,
    config: Config,
    connect: Callable[[], Device],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    *,
    now: Callable[[], datetime] = _utc_now,
) -> int:
    _validate(args)
    device = connect()
    directory = args.out if args.out is not None else config.capture.dir
    saved = capture_frames(
        device,
        directory,
        args.label,
        interval=args.interval,
        count=args.count,
        sleep=sleep,
        clock=clock,
        now=now,
    )
    print(f"saved {saved} of {args.count} screenshot(s)")
    return 0 if saved == args.count else EXIT_CAPTURE_INCOMPLETE


def capture_frames(
    device: Device,
    directory: Path,
    label: str,
    *,
    interval: float,
    count: int,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    now: Callable[[], datetime],
) -> int:
    """Take ``count`` frames ``interval`` seconds apart; return how many were saved.

    Shot ``n`` is due ``n * interval`` after the first one. A shot that is late (the
    screenshot took longer than the interval) is taken at once and the schedule moves on
    from there, so a slow frame never causes a burst of shots. Each saved path is printed
    in shot order.
    """
    pending: deque[Future[Path]] = deque()
    saved = 0

    def finish(future: Future[Path]) -> None:
        nonlocal saved
        try:
            path = future.result()
        except OSError as exc:
            raise InputError(f"cannot write screenshot to {directory}: {exc}") from exc
        saved += 1
        print(path, flush=True)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="cocbot-capture") as writer:
        try:
            start = clock()
            for number in range(1, count + 1):
                taken = clock()
                try:
                    frame = device.screenshot()
                except (ScreenshotError, WindowResizing, WrongResolutionError) as exc:
                    # Blank, corrupt or rotated frame: skip it, as the supervisor does.
                    log.warning("screenshot %d/%d skipped: %s", number, count, exc)
                else:
                    stamp = now()
                    log.debug("shot %d/%d took %.3f s", number, count, clock() - taken)
                    pending.append(
                        writer.submit(save_png, frame, directory, label, stamp, sequence=number)
                    )
                while pending and (pending[0].done() or len(pending) > MAX_PENDING_WRITES):
                    finish(pending.popleft())
                if number == count:
                    break
                due = start + number * interval
                current = clock()
                if due > current:
                    sleep(due - current)
                else:
                    log.debug("shot %d/%d is %.3f s late", number + 1, count, current - due)
                    start = current - number * interval
            while pending:
                finish(pending.popleft())
        finally:
            # Stopped early (Ctrl+C, a device or a write error): the frames already taken
            # are still written and listed; the original error then propagates unchanged.
            while pending:
                try:
                    finish(pending.popleft())
                except Exception as exc:
                    log.warning("queued screenshot not saved: %s", exc)
    return saved
