"""``cocbot army``: select the army from the cookbook, or read the army editor."""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from cocbot.army_cookbook import load_cookbook_vision, read_cards, read_tab
from cocbot.army_flow import ArmyStatus
from cocbot.army_run import load_army_files, make_select
from cocbot.config import Config
from cocbot.device import Device
from cocbot.geometry import Frame
from cocbot.lock import InputLock
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

EXIT_ARMY_ABORTED = 3


def add_parser(commands: argparse._SubParsersAction) -> None:
    army = commands.add_parser(
        "army", help="select the army from the cookbook (config/army.toml) or read the editor"
    )
    mode = army.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--select",
        action="store_true",
        help="from the village: open Edit Army, tap Use of the configured recipe, go home",
    )
    mode.add_argument(
        "--read", action="store_true", help="print the tab and the recipe cards (never taps)"
    )
    army.add_argument(
        "--dry-run",
        action="store_true",
        help="with --select: log the Use tap instead of sending it (navigation taps are sent)",
    )
    army.add_argument(
        "--image", type=Path, metavar="PATH", help="with --read: read a PNG file instead"
    )


def _cmd_read(classifier: ScreenClassifier, frame: Frame) -> int:
    vision = load_cookbook_vision(TEMPLATES_DIR)
    print(f"screen: {classifier.classify(frame).screen.value}")
    print(f"tab: {read_tab(frame) or 'unknown'}")
    for card in read_cards(frame, vision):
        point = card.use_point
        print(f"  {card.recipe}: use at {point.x},{point.y}")
    return 0


def cmd_army(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    frame_for: Callable[[], Frame],
    connect: Callable[[], Device],
    locked: Callable[[str], InputLock],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.read:
        return _cmd_read(classifier, frame_for())
    if args.image is not None:
        print("error: --image goes with --read", file=sys.stderr)
        return 1
    files = load_army_files(config, classifier)
    wanted = files.cfg.wanted()
    print(f"town hall {files.cfg.town_hall}: {', '.join(wanted) or 'no recipe configured'}")
    with locked("selecting the army"):
        select = make_select(
            config, files, classifier, connect(), dry_run=args.dry_run, sleep=sleep, clock=clock
        )
        result = select.run(wanted)
    print(f"cookbook: {', '.join(result.seen) or 'nothing read'}")
    print(f"{result.status.value}: {result.recipe or '-'} (home: {result.home})")
    for path in result.saved:
        print(f"saved {path}")
    if result.status is ArmyStatus.ABORTED:
        print(result.reason, file=sys.stderr)
        return EXIT_ARMY_ABORTED
    if result.reason:
        print(result.reason)
    return 0
