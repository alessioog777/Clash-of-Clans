"""The commands ``cocbot loot`` and ``cocbot scout``."""

import argparse
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

from cocbot.config import MAX_SCOUT_NEXT, Config
from cocbot.device import Device
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Frame
from cocbot.handlers import DryRunDevice
from cocbot.loot import LOOT_NAMES, format_loot, read_loot
from cocbot.scout import Scout, ScoutedEnemy, ScoutStatus
from cocbot.scout_layout import ScoutLayout, load_scout_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

EXIT_SCOUT_ABORTED = 3


def add_parsers(commands: argparse._SubParsersAction) -> None:
    loot = commands.add_parser("loot", help="read the loot of the enemy village on screen")
    loot.add_argument("--image", type=Path, metavar="PATH", help="read a PNG file instead")
    scout = commands.add_parser(
        "scout",
        help="search for opponents, print the loot of each, skip them all and return home",
    )
    scout.add_argument(
        "--max-next",
        type=int,
        metavar="N",
        help=f'at most this many taps on "next" (0..{MAX_SCOUT_NEXT}, default: scout.max_next)',
    )
    scout.add_argument(
        "--dry-run", action="store_true", help="log the first tap instead of sending it and stop"
    )


def scout_layout(config: Config) -> ScoutLayout:
    layout = load_scout_layout(config.scout.layout_file, TEMPLATES_DIR, config.size)
    if layout is None:
        raise VisionError(
            f"the scout layout {config.scout.layout_file} does not fit {config.size} frames"
        )
    return layout


def cmd_loot(config: Config, frame: Frame) -> int:
    """A single read; the scout routine takes a value only when two reads agree."""
    loot = read_loot(frame, scout_layout(config).loot)
    for name in LOOT_NAMES:
        value = getattr(loot, name)
        print(f"{name}: {'unknown' if value is None else value}")
    return 0


def cmd_scout(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], Device],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.max_next is not None and not 0 <= args.max_next <= MAX_SCOUT_NEXT:
        raise InputError(f"--max-next must be between 0 and {MAX_SCOUT_NEXT}, got {args.max_next}")
    layout = scout_layout(config)
    if not classifier.has_definitions:
        raise VisionError(f"no screen definitions for {config.size} frames: nothing can be tapped")
    device = connect()
    if args.dry_run:
        device = DryRunDevice(device)

    def show(enemy: ScoutedEnemy) -> None:
        verdict = "stay" if enemy.accepted else "skip"
        print(f"enemy {enemy.number}: {format_loot(enemy.loot)} -> {verdict}", flush=True)

    scout = Scout(config.scout, layout, classifier, device, sleep=sleep, clock=clock, on_enemy=show)
    result = scout.run(args.max_next)
    aborted = result.status is ScoutStatus.ABORTED
    # A closed output pipe made the routine go home; it does not hide the exit code.
    with contextlib.suppress(OSError):
        print(
            f"{result.status.value}: {len(result.enemies)} enemy village(s), "
            f"{result.next_taps} next tap(s), home village: {'yes' if result.home else 'no'}"
        )
    if result.reason:
        with contextlib.suppress(OSError):
            print(result.reason, file=sys.stderr if aborted else sys.stdout)
    return EXIT_SCOUT_ABORTED if aborted else 0
