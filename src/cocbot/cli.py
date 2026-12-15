"""Command line interface: ``cocbot <command>`` or ``python -m cocbot <command>``."""

import argparse
import logging
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from cocbot import __version__
from cocbot.config import Config, LoggingConfig, load_config
from cocbot.device import require_swipe
from cocbot.doctor import format_results, run_checks
from cocbot.emulator import build_session
from cocbot.errors import BotError, InputError
from cocbot.geometry import Point, require_point
from cocbot.proc import Runner, run_command
from cocbot.screencap import decode_frame, require_label, save_png
from cocbot.state import GameState
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, load_screens

log = logging.getLogger("cocbot.cli")

EXIT_DOCTOR_FAILED = 4
_LOGGER_NAME = "cocbot"
_HANDLER_MARK = "_cocbot_handler"
_FILE_ONLY = "file_only"


class _ConsoleFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not getattr(record, _FILE_ONLY, False)


def setup_logging(cfg: LoggingConfig, *, verbose: bool = False) -> None:
    """Attach a stderr handler and a rotating file handler to the ``cocbot`` logger.

    Idempotent: handlers from an earlier call are closed and replaced.
    """
    logger = logging.getLogger(_LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            logger.removeHandler(handler)
            handler.close()
    level = logging.getLevelName(cfg.level)
    console_level = logging.DEBUG if verbose else level

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    console.addFilter(_ConsoleFilter())

    cfg.dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        cfg.dir / "cocbot.log",
        maxBytes=cfg.max_bytes,
        backupCount=cfg.backup_count,
        encoding="utf-8",
        delay=True,
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    for handler in (console, file_handler):
        setattr(handler, _HANDLER_MARK, True)
        logger.addHandler(handler)
    logger.setLevel(min(level, console_level))
    logger.propagate = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cocbot", description="Clash of Clans bot for the LDPlayer emulator (stage 1)."
    )
    parser.add_argument("--version", action="version", version=f"cocbot {__version__}")
    parser.add_argument(
        "--config", type=Path, metavar="PATH", help="override file merged over config/default.toml"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="debug output on the console")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    commands.add_parser("doctor", help="run read-only health checks")
    commands.add_parser("start", help="launch the dedicated instance and wait for boot")
    commands.add_parser("stop", help="quit the dedicated instance")

    screenshot = commands.add_parser("screenshot", help="save one frame as PNG")
    screenshot.add_argument("--label", default="screenshot", help="file name label [a-z0-9_-]")
    screenshot.add_argument("--out", type=Path, metavar="DIR", help="output directory")

    tap = commands.add_parser("tap", help="tap one point")
    tap.add_argument("x", type=int)
    tap.add_argument("y", type=int)

    swipe = commands.add_parser("swipe", help="swipe between two points")
    for name in ("x1", "y1", "x2", "y2"):
        swipe.add_argument(name, type=int)
    swipe.add_argument("--duration-ms", type=int, default=300)

    screen = commands.add_parser("screen", help="classify the current screen")
    screen.add_argument("--image", type=Path, metavar="PATH", help="classify a PNG file instead")
    return parser


def _cmd_doctor(config: Config, runner: Runner) -> int:
    results = run_checks(config, runner)
    print(format_results(results))
    failed = sum(1 for result in results if result.status == "fail")
    print(f"\n{failed} check(s) failed" if failed else "\nno failed checks")
    return EXIT_DOCTOR_FAILED if failed else 0


def _cmd_screenshot(args: argparse.Namespace, config: Config, session_factory) -> int:
    try:
        require_label(args.label)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    frame = session_factory().connect().screenshot()
    directory = args.out if args.out is not None else config.capture.dir
    try:
        path = save_png(frame, directory, args.label, datetime.now(UTC))
    except OSError as exc:
        raise InputError(f"cannot write screenshot to {directory}: {exc}") from exc
    print(path)
    return 0


def _cmd_screen(args: argparse.Namespace, config: Config, session_factory) -> int:
    definitions = load_screens(
        config.vision.screens_file, TEMPLATES_DIR, config.vision, config.size
    )
    classifier = ScreenClassifier(
        definitions, config.vision.min_score, config.vision.ambiguity_margin
    )
    if args.image is not None:
        try:
            raw = args.image.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {args.image}: {exc}") from exc
        frame = decode_frame(raw, config.size, reject_blank=False)
    else:
        frame = session_factory().connect().screenshot()
    result = classifier.classify(frame)
    state = GameState()
    state.update_screen(result.screen, result.score, time.time())
    print(f"screen: {state.screen.value}")
    print(f"score: {state.screen_score:.3f}")
    for detail in result.details:
        mark = "matched" if detail.matched else "no match"
        print(f"  {detail.screen.value}: {detail.score:.3f} ({mark})")
        for anchor_name, score in detail.anchor_scores:
            print(f"    {anchor_name}: {score:.3f}")
    return 0


def _dispatch(
    args: argparse.Namespace,
    config: Config,
    runner: Runner,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    def session_factory():
        return build_session(config, runner, sleep=sleep, clock=clock)

    command = args.command
    if command == "doctor":
        return _cmd_doctor(config, runner)
    if command == "start":
        session = session_factory()
        inst = session.start()
        print(f"instance {inst.name!r} is running, adb serial: {session.serial}")
        return 0
    if command == "stop":
        session_factory().stop()
        print(f"instance {config.emulator.instance_name!r} is stopped")
        return 0
    if command == "screenshot":
        return _cmd_screenshot(args, config, session_factory)
    if command == "tap":
        point = require_point(Point(args.x, args.y), config.size)
        session_factory().connect().tap(point)
        print(f"tapped {point.x},{point.y}")
        return 0
    if command == "swipe":
        start, end = Point(args.x1, args.y1), Point(args.x2, args.y2)
        require_swipe(start, end, args.duration_ms, config.size)
        session_factory().connect().swipe(start, end, args.duration_ms)
        print(f"swiped {start.x},{start.y} -> {end.x},{end.y} in {args.duration_ms} ms")
        return 0
    if command == "screen":
        return _cmd_screen(args, config, session_factory)
    raise InputError(f"unknown command: {command}")


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    args = build_parser().parse_args(argv)
    logging_ready = False
    try:
        config = load_config(args.config)
        try:
            setup_logging(config.logging, verbose=args.verbose)
        except OSError as exc:
            raise InputError(f"cannot set up logging in {config.logging.dir}: {exc}") from exc
        logging_ready = True
        log.debug("command: %s", args.command)
        return _dispatch(args, config, runner if runner is not None else run_command, sleep, clock)
    except BotError as exc:
        if logging_ready:
            # Traceback goes to the log file only; the console gets one line.
            log.error("%s failed", args.command, exc_info=True, extra={_FILE_ONLY: True})
        print(f"error: {' '.join(str(exc).split())}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
