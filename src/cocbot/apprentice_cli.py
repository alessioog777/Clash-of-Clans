"""``cocbot apprentice``: one call of the Builder's Apprentice (``apprentice_flow``);
``--read IMAGE ...``: what his readers see on saved frames (files only: no device, no
input, no lock). ``--dry-run`` logs the first input instead of sending it and ends.

The explicit call ignores ``[apprentice] enabled`` (which only gates ``cocbot run``).
"""

import argparse
import contextlib
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.apprentice_flow import Status
from cocbot.apprentice_run import make_flow
from cocbot.apprentice_vision import (
    assign_rows,
    available_face,
    confirm_button,
    dialog_shown,
    ready,
    soonest,
    working,
)
from cocbot.config import Config
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.handlers import DryRunDevice
from cocbot.screencap import decode_frame
from cocbot.vision import ScreenClassifier

FAILED = (Status.REFUSED, Status.DANGER)


def add_parsers(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "apprentice", help="assign the Builder's Apprentice to the upgrade that ends first"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="log the first input instead of sending it"
    )
    parser.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the apprentice readers see on saved frames; sends nothing",
    )


def describe(frame: Frame) -> list[str]:
    face = available_face(frame)
    lines = [f"label Available: {face is not None}"]
    if dialog_shown(frame):
        rows = assign_rows(frame)
        choice = soonest(rows)
        lines.append(f"dialog: ready={ready(frame)} working={working(frame)}")
        lines += [
            f"  row y={row.button.y} minutes={row.minutes if row.minutes is not None else '?'}"
            + ("  <- soonest" if row is choice else "")
            for row in rows
        ]
    confirm = confirm_button(frame)
    if confirm is not None:
        lines.append(f"popup: Confirm at ({confirm.x}, {confirm.y})")
    return lines


def read_files(paths: Sequence[Path], config: Config) -> list[str]:
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        lines.append(f"== {path.name}")
        lines += describe(decode_frame(raw, config.size, reject_blank=False))
    return lines


def cmd_apprentice(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    if args.read:
        print("\n".join(read_files(args.read, config)))
        return 0
    with locked("assigning the apprentice"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)  # type: ignore[arg-type]
        flow = make_flow(config, classifier, device, sleep=sleep, clock=clock)  # type: ignore[arg-type]
        result = flow.run()
    minutes = "-" if result.minutes is None else result.minutes
    print(
        f"apprentice: {result.status.value} minutes={minutes} "
        f"taps={','.join(result.taps) or '-'} ({result.reason or '-'})"
    )
    return 1 if result.status in FAILED else 0
