"""``cocbot night``: one trip to the night village by the ``[night]`` rules.

It starts in the home village or in the night village and ends in the home village.
``enabled`` is ignored (it is for ``cocbot run``). Without an option the whole trip is made
as configured and ``dry_run`` (default true) is obeyed; ``--collect``, ``--upgrade`` and
``--attack N`` say themselves what is to be done and are never dry. ``--dry-run`` logs the
first input and ends, ``--look`` sends nothing and says what is seen, ``--read IMAGE ...``
does so for saved frames (no device, no lock).
"""

import argparse
import contextlib
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from cocbot.config import Config
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.items_cli import dump_saver
from cocbot.night_attack import NightAttacker
from cocbot.night_bubbles import night_bubbles
from cocbot.night_config import MAX_BATTLES_PER_TRIP, NightConfig, night_config
from cocbot.night_flow import Battles, Part, configured_parts, make_flow_factory
from cocbot.night_hand import NightHand
from cocbot.night_result import STOPS, NightResult
from cocbot.night_rows import night_panel, read_night_dialog, read_night_page
from cocbot.night_state import night_log
from cocbot.night_travel import home_boat
from cocbot.night_troop import read_troop_offer
from cocbot.night_view import find_boat, find_cart, night_view, outpost_shown
from cocbot.night_vision import builders_free, lab_free, night_resources, star_counter
from cocbot.screencap import decode_frame
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

# The fights of a trip (``night_flow.NightFlow.battles``); None: this trip cannot fight.
BATTLES: Callable[[NightHand], Battles] | None = NightAttacker

COLLECT_PARTS = frozenset({Part.COLLECT, Part.CART, Part.CLOCK})
UPGRADE_PARTS = frozenset({Part.UPGRADE, Part.LAB})


def _battles(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= MAX_BATTLES_PER_TRIP:
        raise argparse.ArgumentTypeError(f"needs a number from 1 to {MAX_BATTLES_PER_TRIP}")
    return int(text)


def add_night_parsers(commands: argparse._SubParsersAction) -> None:
    night = commands.add_parser(
        "night",
        help="one trip to the night village by [night] rules, and back home",
        description="One trip to the night village and back. Without an option: everything "
        "[night] switches on, and nothing is sent while [night] dry_run is true. --collect, "
        "--upgrade and --attack do what they say even then.",
    )
    how = night.add_mutually_exclusive_group()
    how.add_argument("--look", action="store_true", help="say what is seen; sends nothing")
    how.add_argument(
        "--dry-run", action="store_true", help="log the first input instead of sending it"
    )
    how.add_argument(
        "--collect",
        action="store_true",
        help="only the bubbles, the elixir cart and the free boost (ignores dry_run)",
    )
    how.add_argument(
        "--upgrade", action="store_true", help="only buildings and troops (ignores dry_run)"
    )
    how.add_argument(
        "--attack", type=_battles, metavar="N", help="only up to N battles (ignores dry_run)"
    )
    how.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the readers see on saved frames; sends nothing",
    )


# --- looking -----------------------------------------------------------------------------
def _pair(value: tuple[int, int] | None) -> str:
    return "?" if value is None else f"{value[0]}/{value[1]}"


def _village(frame: Frame) -> list[str]:
    have, view = night_resources(frame), night_view(frame)
    bubbles = ", ".join(f"{b.kind}@{b.at.x},{b.at.y}" for b in night_bubbles(frame))
    return [
        f"gold={have.gold} elixir={have.elixir} gems={have.gems}",
        f"builders={_pair(builders_free(frame))} lab={_pair(lab_free(frame))} "
        f"stars={_pair(star_counter(frame))}",
        f"view: {'ok' if view.ok else view.reason or 'unknown'} outpost={outpost_shown(frame)} "
        f"boat={find_boat(frame) is not None} cart={find_cart(frame) is not None}",
        f"bubbles: {bubbles or '-'}",
    ]


def _panel(frame: Frame) -> list[str]:
    lines = [f"panel: {night_panel(frame) or 'not read'}"]
    for row in read_night_page(frame):
        marks = [mark for mark in ("new", "busy", "locked") if getattr(row, mark)]
        price = f"{row.price} {row.resource}" if row.price is not None else "no price"
        paid = {True: "affordable", False: "too expensive", None: "-"}[row.affordable]
        lines.append(
            f"  {row.name or '?'} x{row.count or '?'} level={row.level or '?'} {price} {paid}"
            + "".join(f" {mark}" for mark in marks)
        )
    return lines


def describe(frame: Frame, screen: Screen) -> list[str]:
    """What the readers see on one frame."""
    lines = [f"screen: {screen.value}"]
    if screen is Screen.VILLAGE:
        lines.append(f"boat: {home_boat(frame) is not None}")
    elif screen is Screen.NIGHT_VILLAGE:
        lines += _village(frame)
    elif screen is Screen.NIGHT_MENU:
        lines += _panel(frame)
    elif screen is Screen.NIGHT_UPGRADE_DIALOG:
        dialog, why = read_night_dialog(frame)
        lines.append(
            f"upgrade: not read ({why})"
            if dialog is None
            else f"upgrade: {dialog.name} {dialog.level} for {dialog.price} {dialog.resource}"
        )
    elif screen is Screen.NIGHT_TROOP_DIALOG:
        offer, why = read_troop_offer(frame)
        lines.append(
            f"troop: not read ({why})"
            if offer is None
            else f"troop: level {offer.level} for {offer.price} {offer.resource}, "
            f"framed row: {offer.framed or 'not read'}"
        )
    return lines


def read_files(paths: Sequence[Path], config: Config, classifier: ScreenClassifier) -> list[str]:
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        frame = decode_frame(raw, config.size, reject_blank=False)
        lines += [f"== {path.name}", *describe(frame, classifier.classify(frame).screen)]
    return lines


# --- the trip ------------------------------------------------------------------------------
def plan(args: argparse.Namespace, night: NightConfig) -> tuple[NightConfig, frozenset[Part], int]:
    """(the rules, the parts, how many battles) of this call."""
    live = replace(night, dry_run=False)
    if args.collect:
        return live, COLLECT_PARTS, 0
    if args.upgrade:
        return live, UPGRADE_PARTS, 0
    if args.attack is not None:
        return live, frozenset({Part.BATTLE}), args.attack
    if args.dry_run:
        night = replace(night, dry_run=True)
    return night, configured_parts(night), night.max_battles_per_trip


def summary(result: NightResult) -> str:
    line = (
        f"night: {result.status.value} collected={','.join(result.collected) or '-'} "
        f"upgrades={len(result.upgrades)} battles={result.battles} stars={result.stars} "
        f"inputs={len(result.taps)} ({result.reason or '-'})"
    )
    started = [f"  started: {what}" for what in result.upgrades]
    return "\n".join([line, *started, *(f"  left: {note}" for note in result.notes)])


def cmd_night(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    if args.read:
        print("\n".join(read_files(args.read, config, classifier)))
        return 0
    night, parts, battles = plan(args, night_config(args.config))
    if args.attack is not None and BATTLES is None:
        raise InputError("night --attack: battles in the night village are not available")
    if args.look:
        frame = connect().screenshot()  # type: ignore[attr-defined]
        print("\n".join(describe(frame, classifier.classify(frame).screen)))
        return 0
    factory = make_flow_factory(
        config,
        night,
        classifier,
        night_log(config.logging.dir),
        save=dump_saver(config.capture.dir),
        battles=BATTLES,
        sleep=sleep,
        clock=clock,
    )
    with locked("Nachtwelt"):
        result = factory(connect()).run(parts, battles)  # type: ignore[arg-type]
    print(summary(result))
    return 1 if result.status in STOPS else 0
