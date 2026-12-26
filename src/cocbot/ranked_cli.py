"""``cocbot ranked``: read the ranked card once. ``cocbot run --ranked`` plays (``ranked_run``)."""

import argparse
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Frame
from cocbot.items_cli import dump_saver
from cocbot.ranked_look import CardState, RankedCard, ranked_army, ranked_card
from cocbot.ranked_search import RankedSearch
from cocbot.scout_layout import load_scout_layout
from cocbot.screencap import decode_frame
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.ranked")

# The game was not at home afterwards, or the card was not read.
EXIT_NOT_READ = 5
# A run with these would do something else beside, or a second kind of attack.
NOT_WITH = ("attack", "upgrade", "items", "research", "night", "night_farm")


def add_ranked_parser(commands: argparse._SubParsersAction) -> None:
    ranked = commands.add_parser(
        "ranked", help="read the ranked card of the attack menu (to play: cocbot run --ranked)"
    )
    how = ranked.add_mutually_exclusive_group(required=True)
    how.add_argument(
        "--look",
        action="store_true",
        help="open the attack menu, read the card and go home; never signs up or attacks",
    )
    how.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the reader sees on saved frames; sends nothing",
    )


def add_run_flag(run: argparse.ArgumentParser) -> None:
    run.add_argument(
        "--ranked",
        action="store_true",
        help="play the ranked attacks that are left in the tournament, then end; with --once "
        "exactly one. Not with any other routine but --army",
    )


def check_ranked(args: argparse.Namespace) -> None:
    """A ranked run does nothing else."""
    if not args.ranked:
        return
    given = [f"--{name.replace('_', '-')}" for name in NOT_WITH if getattr(args, name, False)]
    if given:
        raise InputError(f"run --ranked goes alone, not with {', '.join(given)}")


def describe_card(card: RankedCard | None) -> str:
    if card is None:
        return "ranked: no card"
    if card.state is CardState.OPEN:
        return f"ranked: open used={card.used} total={card.total} left={card.left}"
    if card.state is CardState.NONE_LEFT:
        return f"ranked: none_left used={card.used} total={card.total}"
    return f"ranked: {card.state.value}"


def describe_frame(frame: Frame) -> list[str]:
    lines = [describe_card(ranked_card(frame))]
    army = ranked_army(frame)
    if army is not None:
        lines.append(
            f"ranked army: heroes={army.heroes} troops={army.camps} spells={army.spells} "
            f"full={army.full}"
        )
    return lines


def read_files(paths: Sequence[Path], config: Config) -> int:
    for path in paths:
        try:
            frame = decode_frame(path.read_bytes(), config.size, reject_blank=False)
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        print(path)
        for line in describe_frame(frame):
            print(f"  {line}")
    return 0


def cmd_ranked(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], Device],
    locked,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.read:
        return read_files(args.read, config)
    layout = load_scout_layout(config.scout.layout_file, TEMPLATES_DIR, config.size)
    if layout is None:
        raise VisionError(f"the scout layout does not fit {config.size} frames")
    with locked("reading the ranked card"):
        search = RankedSearch(
            config.scout, layout, classifier, connect(), save=dump_saver(config.capture.dir),
            sleep=sleep, clock=clock, look_only=True,
        )  # fmt: skip
        result = search.run()
    print(describe_card(search.card))
    if result.reason:
        print(f"  {result.reason}")
    if not result.home:
        print("  the home village is not shown: please look at the game")
    read = search.card is not None and search.card.state is not CardState.UNKNOWN
    return 0 if read and result.home else EXIT_NOT_READ
