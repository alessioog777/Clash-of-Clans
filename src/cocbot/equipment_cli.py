"""``cocbot equipment``: one call of the hero equipment feature from the village;
``--read IMAGE ...``: what its readers see on saved frames (files only: no device, no
input, no lock). In ``cocbot run`` the routine is on when ``[equipment] enabled``.

``cocbot equipment`` ignores ``enabled`` and obeys ``[equipment] dry_run``; ``--dry-run``
sends nothing at all (the first tap is logged and the call ends); ``--limit`` caps the
upgrades of this call below ``max_upgrades_per_call``.
"""

import argparse
import contextlib
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.apprentice_run import chain
from cocbot.config import Config
from cocbot.equipment_flow import EquipmentStatus
from cocbot.equipment_rules import choose
from cocbot.equipment_run import make_equipment, make_flow_factory
from cocbot.equipment_vision import (
    confirm_label,
    dialog_shown,
    forge_shown,
    read_dialog_ore,
    read_ore,
    read_price_line,
    read_rows,
    title_item,
    title_question,
)
from cocbot.errors import InputError
from cocbot.handlers import DryRunDevice
from cocbot.items_cli import dump_saver
from cocbot.screencap import decode_frame
from cocbot.state import Screen
from cocbot.supervisor import Handler, handle_unknown
from cocbot.upgrade_menu_close import StrayCloser
from cocbot.vision import ScreenClassifier

_OK = (EquipmentStatus.UPGRADED, EquipmentStatus.NOTHING, EquipmentStatus.DRY_RUN)


def add_equipment_parser(commands: argparse._SubParsersAction) -> None:
    equipment = commands.add_parser(
        "equipment", help="upgrade equipped hero equipment with ore by [equipment] rules"
    )
    equipment.add_argument(
        "--dry-run", action="store_true", help="log the inputs instead of sending them"
    )
    equipment.add_argument("--limit", type=int, metavar="N", help="upgrade at most N items")
    equipment.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the equipment readers see on saved frames; sends nothing",
    )


def describe(frame, config: Config) -> list[str]:
    lines = [f"hero equipment tab: {forge_shown(frame)}"]
    if forge_shown(frame):
        ore = read_ore(frame)
        rows = read_rows(frame)
        lines.append(f"ore: {ore}")
        lines += [f"  {row.item} y={row.top} price={row.price}" for row in rows]
        _, why = choose(config.equipment, rows, ore)
        lines += [f"  rule: {line}" for line in why]
    if dialog_shown(frame):
        lines.append(
            f"dialog: item={title_item(frame) or '?'} question={title_question(frame)} "
            f"confirm={confirm_label(frame)} price={read_price_line(frame)} "
            f"ore={read_dialog_ore(frame)}"
        )
    return lines


def read_files(paths: Sequence[Path], config: Config) -> list[str]:
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        lines.append(f"== {path.name}")
        lines += describe(decode_frame(raw, config.size, reject_blank=False), config)
    return lines


def cmd_equipment(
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
    cfg = config.equipment
    limit = cfg.max_upgrades_per_call if args.limit is None else args.limit
    if not 1 <= limit <= cfg.max_upgrades_per_call:
        raise InputError(f"--limit must be 1..{cfg.max_upgrades_per_call}, got {limit}")
    dump = dump_saver(config.capture.dir)
    factory = make_flow_factory(classifier, cfg, dump=dump, sleep=sleep, clock=clock)
    with locked("upgrading hero equipment"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)  # type: ignore[arg-type]
        result = factory(device).run(limit)  # type: ignore[arg-type]
    print("\n".join(result.lines))
    for item, price in result.upgraded:
        print(f"upgraded {item} for {price}")
    print(f"{result.status.value} taps={','.join(result.taps) or '-'} ({result.reason or '-'})")
    return 0 if result.status in _OK else 1


def add_to_run(
    config: Config,
    classifier: ScreenClassifier,
    extra: dict[str, object],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> None:
    """``cocbot run`` with ``[equipment] enabled``: the routine after the village wrapper
    already in ``extra["army"]`` (chores, upgrade, army, apprentice, equipment, attack),
    and the closers: ``StrayCloser``'s (kept when already there) for a builder menu left
    open, and on an unknown screen or the builder menu the routine's ``stray`` tidy after
    an interrupted call. Nothing changes while ``enabled`` is false."""
    dump = dump_saver(config.capture.dir)
    routine = make_equipment(config, classifier, dump=dump, sleep=sleep, clock=clock)
    if routine is None:
        return
    extra["army"] = chain(extra.get("army"), routine.wrap)  # type: ignore[arg-type]
    found = extra.get("closers")
    closers: dict[Screen, Handler] = (
        dict(found) if isinstance(found, dict) else StrayCloser(classifier, clock).handlers()
    )
    closers[Screen.UNKNOWN] = routine.stray(handle_unknown)
    closers[Screen.BUILDER_MENU] = routine.stray(closers.get(Screen.BUILDER_MENU, handle_unknown))
    extra["closers"] = closers
