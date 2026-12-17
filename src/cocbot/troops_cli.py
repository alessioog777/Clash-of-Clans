"""The command ``cocbot troops``: read the troop bar of the enemy village on screen."""

import argparse
from pathlib import Path

from cocbot.config import Config
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.troop_bar import TroopBarLayout, format_troop_bar, load_troop_bar_layout, read_troop_bar
from cocbot.vision import TEMPLATES_DIR


def add_parsers(commands: argparse._SubParsersAction) -> None:
    troops = commands.add_parser(
        "troops", help="read the troop bar of the enemy village on screen (sends no input)"
    )
    troops.add_argument("--image", type=Path, metavar="PATH", help="read a PNG file instead")


def troop_bar_layout(config: Config) -> TroopBarLayout:
    layout = load_troop_bar_layout(config.attack.layout_file, TEMPLATES_DIR, config.size)
    if layout is None:
        raise VisionError(
            f"the attack layout {config.attack.layout_file} does not fit {config.size} frames"
        )
    return layout


def cmd_troops(config: Config, frame: Frame) -> int:
    """A single read of one frame; it neither taps nor selects anything."""
    for line in format_troop_bar(read_troop_bar(frame, troop_bar_layout(config))):
        print(line)
    return 0
