"""Command line interface: ``cocbot <command>`` or ``python -m cocbot <command>``."""

import argparse
import logging
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from cocbot import __version__
from cocbot.app_run import cmd_app
from cocbot.apprentice_cli import add_parsers as add_apprentice_parsers
from cocbot.apprentice_cli import cmd_apprentice
from cocbot.army_cli import add_parser as add_army_parser
from cocbot.army_cli import cmd_army
from cocbot.attack_cli import add_parsers as add_attack_parsers
from cocbot.attack_cli import cmd_attack
from cocbot.capture_cli import add_parser as add_capture_parser
from cocbot.capture_cli import cmd_capture
from cocbot.collect import annotate, detect_bubbles, is_covered, tap_order
from cocbot.config import Config, load_config
from cocbot.control_files import CASTLE, FIX_SCREEN
from cocbot.device import require_swipe
from cocbot.doctor import format_results, run_checks
from cocbot.emulator import build_session
from cocbot.equipment_cli import add_equipment_parser, cmd_equipment
from cocbot.errors import BotError, InputError, VisionError
from cocbot.geometry import Frame, Point, require_point
from cocbot.items_cli import add_parsers as add_items_parsers
from cocbot.items_cli import add_run_flag as add_items_flag
from cocbot.items_cli import cmd_items
from cocbot.lock import InputLock
from cocbot.log_setup import FILE_ONLY, setup_logging
from cocbot.night_cli import add_night_parsers, cmd_night
from cocbot.night_run import add_run_flag as add_night_flag
from cocbot.obstacles_cli import add_parsers as add_obstacles_parsers
from cocbot.obstacles_cli import cmd_obstacles
from cocbot.panel import add_parser as add_panel_parser
from cocbot.panel import cmd_panel
from cocbot.proc import Runner, run_command
from cocbot.ranked_cli import add_ranked_parser, cmd_ranked
from cocbot.ranked_cli import add_run_flag as add_ranked_flag
from cocbot.research_cli import add_parsers as add_research_parsers
from cocbot.research_cli import add_run_flag as add_research_flag
from cocbot.research_cli import cmd_research
from cocbot.rewards_cli import add_parsers as add_rewards_parsers
from cocbot.rewards_cli import cmd_rewards
from cocbot.run_cli import build_classifier as _build_classifier
from cocbot.run_cli import cmd_run as _cmd_run
from cocbot.scout_cli import add_parsers as add_scout_parsers
from cocbot.scout_cli import cmd_loot, cmd_scout
from cocbot.screen_modes import mend, user_folder
from cocbot.screencap import decode_frame, require_label, save_png
from cocbot.state import GameState
from cocbot.troops_cli import add_parsers as add_troops_parsers
from cocbot.troops_cli import cmd_troops
from cocbot.upgrade_cli import add_parsers as add_upgrade_parsers
from cocbot.upgrade_cli import cmd_upgrade
from cocbot.village import VillageLayout, format_resources, load_village_layout, read_resources
from cocbot.vision import TEMPLATES_DIR
from cocbot.war_cli import add_war_parser, cmd_war
from cocbot.war_plan_cli import add_war_plan_parser, cmd_war_plan
from cocbot.win32 import WindowApi, go_first
from cocbot.win32_place import Win32Screens
from cocbot.window_game import build_window_session

log = logging.getLogger("cocbot.cli")

EXIT_DOCTOR_FAILED = 4

# Besides `run`: the commands that can fight. They go before other programs of the PC.
FIGHTS = frozenset({"attack", "night", "war"})


def _add_fix_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        FIX_SCREEN,
        action="store_true",
        help="when the game picture is not 16:10: restart the game with a 16:10 screen for a "
        "moment (the screen flickers for about 20 s), also at every later restart of a run; a "
        "dry run does it at its start, too. A 16:9 screen (1920x1080) needs it only for what "
        "does not work there yet, such as ranked attacks and the bases of the clan war",
    )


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
    parser.add_argument("--quiet", action="store_true", help="only errors on the console")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    commands.add_parser("doctor", help="run read-only health checks")
    start = commands.add_parser(
        "start", help="start the game window, or launch the emulator instance and wait for boot"
    )
    _add_fix_flag(start)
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
    run.add_argument(
        "--walls-only",
        action="store_true",
        help="with --upgrade: full storages buy walls from the builder menu, nothing else",
    )
    _add_fix_flag(run)
    add_items_flag(run)
    run.add_argument("--army", action="store_true", help="also select the army (config/army.toml)")
    run.add_argument(
        CASTLE,
        action=argparse.BooleanOptionalAction,
        help="ask the clan for troops, or not, whatever [castle] enabled says",
    )
    add_research_flag(run)
    add_night_flag(run)
    add_ranked_flag(run)

    resources = commands.add_parser("resources", help="read the resource counters of the village")
    resources.add_argument("--image", type=Path, metavar="PATH", help="read a PNG file instead")

    bubbles = commands.add_parser(
        "bubbles", help="list the collect bubbles a pass would tap (never taps)"
    )
    bubbles.add_argument("--image", type=Path, metavar="PATH", help="inspect a PNG file instead")
    bubbles.add_argument(
        "--annotate", action="store_true", help="save the frame with the findings drawn in"
    )

    add_panel_parser(commands)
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
    add_obstacles_parsers(commands)
    add_rewards_parsers(commands)
    add_night_parsers(commands)
    add_ranked_parser(commands)
    add_war_parser(commands)
    add_war_plan_parser(commands)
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
    result = classifier.classify(frame, every=True)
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
    fix = getattr(args, "fix_screen", False)
    if fix and not window_backend:
        raise InputError(f'{FIX_SCREEN} works only with the game window ([bot] backend = "window")')

    def session_factory():
        if window_backend:
            return build_window_session(
                config, runner, window_api, fix_screen=fix, must_be_right=command == "start",
                end_hung=not getattr(args, "dry_run", False), sleep=sleep, clock=clock,
            )  # fmt: skip
        return build_session(config, runner, sleep=sleep, clock=clock)

    def locked(what: str) -> InputLock:
        """Held by every command that sends input: two of them never run at once."""
        return InputLock(config.logging.dir, what)

    command = args.command
    if window_backend and command in ("start", "run", "panel"):
        mend(user_folder(), Win32Screens)
    if command == "doctor":
        return _cmd_doctor(config, runner, window_api)
    if command == "start":
        session = session_factory()
        if fix:
            print("the game may restart now, and the screen may flicker for about 20 seconds")
            with locked("restarting the game"):
                session.start()
                session.connect()
            print("game window is ready")
            return 0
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
        if fix and args.dry_run:
            log.warning("dry run with %s: the game may be restarted once at the start", FIX_SCREEN)
            print("dry run: only at the start the game may really be restarted, for its shape")
        with locked("starting another run"):
            return _cmd_run(args, config, session_factory, sleep, clock)
    if command == "panel":
        show = cmd_panel if args.terminal or args.plain else cmd_app
        return show(args, config, runner)
    if command == "resources":
        return _cmd_resources(args, config, session_factory)
    if command == "bubbles":
        return _cmd_bubbles(args, config, session_factory)
    connect = lambda: session_factory().connect()  # noqa: E731
    if command in FIGHTS:
        go_first()  # as `run` does: a battle must not wait for other programs
    if command == "capture":
        return cmd_capture(args, config, connect, sleep, clock)
    if command == "loot":
        return cmd_loot(config, _frame_for(args, config, session_factory))
    if command == "troops":
        return cmd_troops(config, _frame_for(args, config, session_factory))
    if command in ("scout", "attack"):
        # Like every command but start and run: the game must already be open.
        classifier = _build_classifier(config)
        act, what = (cmd_scout, "scouting") if command == "scout" else (cmd_attack, "attacking")
        with locked(what):
            return act(args, config, classifier, connect, sleep, clock)
    routines = {
        "upgrade": cmd_upgrade,
        "items": cmd_items,
        "equipment": cmd_equipment,
        "apprentice": cmd_apprentice,
        "research": cmd_research,
        "obstacles": cmd_obstacles,
        "rewards": cmd_rewards,
        "night": cmd_night,
        "ranked": cmd_ranked,
        "war": cmd_war,
        "war-plan": cmd_war_plan,
    }
    if command in routines:
        classifier = _build_classifier(config)
        return routines[command](args, config, classifier, connect, locked, sleep, clock)
    if command == "army":
        frame = lambda: _frame_for(args, config, session_factory)  # noqa: E731
        classifier = _build_classifier(config)
        return cmd_army(args, config, classifier, frame, connect, locked, sleep, clock)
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
            panel = args.command == "panel"
            setup_logging(config.logging, verbose=args.verbose, quiet=args.quiet, panel=panel)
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
            log.error("%s failed", args.command, exc_info=True, extra={FILE_ONLY: True})
        print(f"error: {' '.join(str(exc).split())}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
