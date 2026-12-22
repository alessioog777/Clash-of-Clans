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
from cocbot.apprentice_cli import add_parsers as add_apprentice_parsers
from cocbot.apprentice_cli import cmd_apprentice
from cocbot.apprentice_run import chain, make_apprentice_routine
from cocbot.army_cli import add_parser as add_army_parser
from cocbot.army_cli import cmd_army
from cocbot.army_run import make_army_routine
from cocbot.attack_cli import add_parsers as add_attack_parsers
from cocbot.attack_cli import cmd_attack
from cocbot.capture_cli import add_parser as add_capture_parser
from cocbot.capture_cli import cmd_capture
from cocbot.collect import annotate, detect_bubbles, is_covered, tap_order
from cocbot.config import Config, LoggingConfig, load_config
from cocbot.device import require_swipe
from cocbot.doctor import format_results, run_checks
from cocbot.emulator import build_session
from cocbot.equipment_cli import add_equipment_parser, add_to_run, cmd_equipment
from cocbot.errors import BotError, InputError, VisionError
from cocbot.farm import make_farm
from cocbot.game import AdbGame
from cocbot.geometry import Frame, Point, require_point
from cocbot.handlers import DryRunSession, build_registry
from cocbot.items_cli import add_parsers as add_items_parsers
from cocbot.items_cli import add_run_flag as add_items_flag
from cocbot.items_cli import cmd_items, items_for_run, items_village_wrap
from cocbot.lock import InputLock
from cocbot.proc import Runner, run_command
from cocbot.research_cli import add_parsers as add_research_parsers
from cocbot.research_cli import add_run_flag as add_research_flag
from cocbot.research_cli import cmd_research, research_village_wrap
from cocbot.scout_cli import add_parsers as add_scout_parsers
from cocbot.scout_cli import cmd_loot, cmd_scout
from cocbot.screencap import decode_frame, require_label, save_png
from cocbot.state import GameState
from cocbot.supervisor import Supervisor
from cocbot.troops_cli import add_parsers as add_troops_parsers
from cocbot.troops_cli import cmd_troops
from cocbot.unknown_dump import unknown_dump_for
from cocbot.upgrade_cli import add_parsers as add_upgrade_parsers
from cocbot.upgrade_cli import cmd_upgrade
from cocbot.upgrade_menu_close import StrayCloser
from cocbot.upgrade_run import make_upgrader
from cocbot.village import VillageLayout, format_resources, load_village_layout, read_resources
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, load_screens
from cocbot.win32 import WindowApi
from cocbot.window_game import build_window_session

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
        prog="cocbot",
        description="Clash of Clans bot (Google Play Games window or LDPlayer emulator).",
    )
    parser.add_argument("--version", action="version", version=f"cocbot {__version__}")
    parser.add_argument(
        "--config", type=Path, metavar="PATH", help="override file merged over config/default.toml"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="debug output on the console")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    commands.add_parser("doctor", help="run read-only health checks")
    commands.add_parser(
        "start", help="start the game window, or launch the emulator instance and wait for boot"
    )
    commands.add_parser("stop", help="close the game window, or quit the emulator instance")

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

    run = commands.add_parser("run", help="start the game and supervise it (either backend)")
    run.add_argument("--max-ticks", type=int, metavar="N", help="stop after N loop iterations")
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="log taps and watchdog restarts instead of carrying them out (start-up is real)",
    )
    run.add_argument("--attack", action="store_true", help="also farm: attack by [farm] rules")
    run.add_argument("--upgrade", action="store_true", help="also spend full gold on walls")
    add_items_flag(run)
    run.add_argument("--army", action="store_true", help="also select the army (config/army.toml)")
    add_research_flag(run)

    resources = commands.add_parser("resources", help="read the resource counters of the village")
    resources.add_argument("--image", type=Path, metavar="PATH", help="read a PNG file instead")

    bubbles = commands.add_parser(
        "bubbles", help="list the collect bubbles a pass would tap (never taps)"
    )
    bubbles.add_argument("--image", type=Path, metavar="PATH", help="inspect a PNG file instead")
    bubbles.add_argument(
        "--annotate", action="store_true", help="save the frame with the findings drawn in"
    )

    add_capture_parser(commands)
    add_scout_parsers(commands)
    add_troops_parsers(commands)
    add_attack_parsers(commands)
    add_upgrade_parsers(commands)
    add_items_parsers(commands)
    add_apprentice_parsers(commands)
    add_army_parser(commands)
    add_research_parsers(commands)
    add_equipment_parser(commands)
    return parser


def _cmd_doctor(config: Config, runner: Runner, window_api: WindowApi | None) -> int:
    results = run_checks(config, runner, window_api=window_api)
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


def _build_classifier(config: Config) -> ScreenClassifier:
    definitions = load_screens(
        config.vision.screens_file, TEMPLATES_DIR, config.vision, config.size
    )
    return ScreenClassifier(definitions, config.vision.min_score, config.vision.ambiguity_margin)


def _cmd_run(
    args: argparse.Namespace,
    config: Config,
    session_factory,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.max_ticks is not None and args.max_ticks < 1:
        raise InputError(f"--max-ticks must be at least 1, got {args.max_ticks}")
    classifier = _build_classifier(config)
    # Magic items (--items, [items] enabled): potions before an attack, treats, inside the farm.
    items = items_for_run(args, config, classifier, sleep, clock)
    hook = {} if items is None else {"before_attack": items.before_attack}
    farm = make_farm(config, classifier, sleep=sleep, clock=clock, **hook) if args.attack else None
    farm = items_village_wrap(items, farm)
    upgrade = make_upgrader(config, classifier, sleep=sleep, clock=clock) if args.upgrade else None
    extra: dict[str, object] = {} if upgrade is None else {"upgrade": upgrade}
    if args.army:
        extra["army"] = make_army_routine(config, classifier, sleep=sleep, clock=clock).wrap
    # Lab research (--research, [research] enabled) runs inside the farm's wrapper.
    wrapped = research_village_wrap(args, config, classifier, farm, sleep, clock)
    apprentice = make_apprentice_routine(config, classifier, sleep=sleep, clock=clock)
    if apprentice is not None:  # [apprentice] enabled: after the army, before the attack
        extra["army"] = chain(extra.get("army"), apprentice.wrap)  # type: ignore[arg-type]
    if (upgrade is not None and upgrade.menu is not None) or wrapped is not farm:
        # The builder menu or research is on: a menu, placement or popup left open is closed.
        extra["closers"] = StrayCloser(classifier, clock).handlers()
    add_to_run(config, classifier, extra, sleep, clock)  # [equipment] enabled: after them
    farm = wrapped
    registry = build_registry(config, classifier, sleep=sleep, farm=farm, **extra)
    session = session_factory()
    if args.dry_run:
        session = DryRunSession(session)
        log.info("dry run: taps, swipes and watchdog restarts are logged, not carried out")

    lock_state = None
    if config.bot.backend == "window":
        # The window backend has one game object for the whole run: it is not tied to a
        # device connection.
        def game_factory(_device):
            return session.game

        # Input is ignored while the Windows session is locked: the loop pauses then.
        lock_state = session.lock_state
    else:

        def game_factory(device):
            return AdbGame(
                device.adb,
                config.game,
                poll_interval_s=config.timeouts.poll_interval_s,
                sleep=sleep,
                clock=clock,
            )

    supervisor = Supervisor(
        config,
        session,
        classifier,
        registry,
        game_factory=game_factory,
        sleep=sleep,
        clock=clock,
        dry_run=args.dry_run,
        unknown_dump=unknown_dump_for(config.capture.dir),
        lock_state=lock_state,
    )
    try:
        supervisor.run(args.max_ticks)
    except KeyboardInterrupt:
        # Ctrl+C is the intended way to stop: game and emulator are left running.
        supervisor.log_stop("interrupt")
        print("stopped")
        return 0
    print(f"stopped after {supervisor.ticks} tick(s)")
    return 0


def _frame_for(args: argparse.Namespace, config: Config, session_factory) -> Frame:
    """The frame a read-only command works on: ``--image`` or one live screenshot."""
    if args.image is None:
        return session_factory().connect().screenshot()
    try:
        raw = args.image.read_bytes()
    except OSError as exc:
        raise InputError(f"cannot read image {args.image}: {exc}") from exc
    return decode_frame(raw, config.size, reject_blank=False)


def _village_layout(config: Config) -> VillageLayout:
    layout = load_village_layout(config.village.layout_file, TEMPLATES_DIR, config.size)
    if layout is None:
        raise VisionError(
            f"the village layout {config.village.layout_file} does not fit {config.size} frames"
        )
    return layout


def _cmd_resources(args: argparse.Namespace, config: Config, session_factory) -> int:
    layout = _village_layout(config)
    frame = _frame_for(args, config, session_factory)
    # A single read: a counter that is still counting up shows a number it passes through.
    for line in format_resources(read_resources(frame, layout.counters)):
        print(line)
    return 0


def _cmd_bubbles(args: argparse.Namespace, config: Config, session_factory) -> int:
    layout = _village_layout(config).collect
    frame = _frame_for(args, config, session_factory)
    bubbles = detect_bubbles(frame, layout)
    for bubble in bubbles:
        box = bubble.box
        verdict = "tap" if bubble.tappable else f"skip ({bubble.reason})"
        print(
            f"{bubble.kind} box={box.x},{box.y},{box.w},{box.h} score={bubble.score:.3f} {verdict}"
        )
    order = tap_order(bubbles, config.village.max_taps_per_pass)
    if is_covered(frame, layout):
        print("a dialog-like box covers the village: a pass taps nothing")
        order = []
    print(f"{len(bubbles)} bubble(s) found, a pass would tap {len(order)}:")
    for number, bubble in enumerate(order, start=1):
        point = bubble.center()
        print(f"  {number}. {bubble.kind} at {point.x},{point.y}")
    if args.annotate:
        directory = config.capture.dir
        try:
            path = save_png(
                annotate(frame, layout, bubbles), directory, "bubbles", datetime.now(UTC)
            )
        except OSError as exc:
            raise InputError(f"cannot write the annotated frame to {directory}: {exc}") from exc
        print(path)
    return 0


def _cmd_screen(args: argparse.Namespace, config: Config, session_factory) -> int:
    classifier = _build_classifier(config)
    frame = _frame_for(args, config, session_factory)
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
    window_api: WindowApi | None,
) -> int:
    window_backend = config.bot.backend == "window"

    def session_factory():
        if window_backend:
            return build_window_session(config, runner, window_api, sleep=sleep, clock=clock)
        return build_session(config, runner, sleep=sleep, clock=clock)

    def locked(what: str) -> InputLock:
        """Held by every command that sends input: two of them never run at once."""
        return InputLock(config.logging.dir, what)

    command = args.command
    if command == "doctor":
        return _cmd_doctor(config, runner, window_api)
    if command == "start":
        session = session_factory()
        inst = session.start()
        if window_backend:
            session.connect()
            print("game window is ready")
        else:
            print(f"instance {inst.name!r} is running, adb serial: {session.serial}")
        return 0
    if command == "stop":
        session_factory().stop()
        if window_backend:
            print("game window is closed")
        else:
            print(f"instance {config.emulator.instance_name!r} is stopped")
        return 0
    if command == "screenshot":
        return _cmd_screenshot(args, config, session_factory)
    if command == "tap":
        point = require_point(Point(args.x, args.y), config.size)
        with locked("tapping"):
            session_factory().connect().tap(point)
        print(f"tapped {point.x},{point.y}")
        return 0
    if command == "swipe":
        start, end = Point(args.x1, args.y1), Point(args.x2, args.y2)
        require_swipe(start, end, args.duration_ms, config.size)
        with locked("swiping"):
            session_factory().connect().swipe(start, end, args.duration_ms)
        print(f"swiped {start.x},{start.y} -> {end.x},{end.y} in {args.duration_ms} ms")
        return 0
    if command == "screen":
        return _cmd_screen(args, config, session_factory)
    if command == "run":
        with locked("starting another run"):
            return _cmd_run(args, config, session_factory, sleep, clock)
    if command == "resources":
        return _cmd_resources(args, config, session_factory)
    if command == "bubbles":
        return _cmd_bubbles(args, config, session_factory)
    if command == "capture":
        return cmd_capture(args, config, lambda: session_factory().connect(), sleep, clock)
    if command == "loot":
        return cmd_loot(config, _frame_for(args, config, session_factory))
    if command == "troops":
        return cmd_troops(config, _frame_for(args, config, session_factory))
    if command == "scout":
        # Like every command but start and run: the game must already be open.
        classifier = _build_classifier(config)
        with locked("scouting"):
            return cmd_scout(
                args, config, classifier, lambda: session_factory().connect(), sleep, clock
            )
    if command == "attack":
        classifier = _build_classifier(config)
        with locked("attacking"):
            return cmd_attack(
                args, config, classifier, lambda: session_factory().connect(), sleep, clock
            )
    if command == "upgrade":
        connect = lambda: session_factory().connect()  # noqa: E731
        return cmd_upgrade(args, config, _build_classifier(config), connect, locked, sleep, clock)
    if command in ("items", "equipment"):
        connect = lambda: session_factory().connect()  # noqa: E731
        cmd = cmd_items if command == "items" else cmd_equipment
        return cmd(args, config, _build_classifier(config), connect, locked, sleep, clock)
    if command == "apprentice":
        connect = lambda: session_factory().connect()  # noqa: E731
        classifier = _build_classifier(config)
        return cmd_apprentice(args, config, classifier, connect, locked, sleep, clock)
    if command == "army":
        connect = lambda: session_factory().connect()  # noqa: E731
        frame = lambda: _frame_for(args, config, session_factory)  # noqa: E731
        classifier = _build_classifier(config)
        return cmd_army(args, config, classifier, frame, connect, locked, sleep, clock)
    if command == "research":
        connect = lambda: session_factory().connect()  # noqa: E731
        return cmd_research(args, config, _build_classifier(config), connect, locked, sleep, clock)
    raise InputError(f"unknown command: {command}")


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    window_api: WindowApi | None = None,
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
        return _dispatch(
            args,
            config,
            runner if runner is not None else run_command,
            sleep,
            clock,
            window_api,
        )
    except BotError as exc:
        if logging_ready:
            # Traceback goes to the log file only; the console gets one line.
            log.error("%s failed", args.command, exc_info=True, extra={_FILE_ONLY: True})
        print(f"error: {' '.join(str(exc).split())}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
