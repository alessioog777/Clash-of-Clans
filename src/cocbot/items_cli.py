"""``cocbot items``: one pass of the items rules from the village; ``--read IMAGE ...``:
what the items readers see on saved frames (files only: no device, no input, no lock);
and the ``--items`` flag of ``cocbot run`` (off by default; with it the routine still
does nothing until ``[items] enabled = true``).

``cocbot items`` ignores ``enabled`` and obeys ``[items] dry_run`` (default true: every
dialog is checked, "Use" is never tapped). ``--dry-run`` sends nothing at all: every
call logs its first tap and ends. ``--before-attack`` decides as right before an attack
that will happen (power potion, loot treats: the caller vouches for the army, as a done
attack does in ``cocbot run``); ``--look`` opens the backpack only to log the items with
a target ("would use X on Y"). The potion log (``items_state``) is shared with
``cocbot run``: a potion either of them used less than its time ago is not used again.
"""

import argparse
import contextlib
import logging
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from cocbot.config import Config, find_root
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.handlers import DryRunDevice
from cocbot.items_config import ItemsConfig, load_items_config
from cocbot.items_flow import GOES_ON, ItemsResult
from cocbot.items_layout import WITH_ICON
from cocbot.items_rules import ATTACK_POTIONS, VILLAGE_POTIONS, Facts, choose_treat, potion_decision
from cocbot.items_run import ItemsScheduler, make_flow_factory, make_items
from cocbot.items_state import potion_log
from cocbot.items_vision import (
    bag_shown,
    dialog_shown,
    dialog_title,
    find_slot,
    home_buttons,
    read_bar,
    sell_button,
    use_button,
)
from cocbot.screencap import decode_frame, save_png
from cocbot.supervisor import Handler, format_event
from cocbot.unknown_dump import SUBDIR
from cocbot.upgrade_layout import BUILDER_STRIP
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.items")

VillageWrap = Callable[[Handler], Handler]


def add_parsers(commands: argparse._SubParsersAction) -> None:
    items = commands.add_parser("items", help="use magic items and event treats by [items] rules")
    items.add_argument(
        "--dry-run", action="store_true", help="log the inputs instead of sending them"
    )
    items.add_argument(
        "--before-attack", action="store_true", help="decide as right before an attack"
    )
    items.add_argument(
        "--look", action="store_true", help="only open the backpack and log what it holds"
    )
    items.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the items readers see on saved frames; sends nothing",
    )


def add_run_flag(run: argparse.ArgumentParser) -> None:
    run.add_argument(
        "--items",
        action="store_true",
        help="also use magic items and treats by [items] (config/items.toml; off by default)",
    )


def items_config(config_path: Path | None) -> ItemsConfig:
    return load_items_config(find_root(), config_path)


def dump_saver(capture_dir: Path) -> Callable[[Frame, str], None]:
    """Frames of unexpected screens go to ``<capture dir>/unknown`` (gitignored)."""

    def save(frame: Frame, label: str) -> None:
        try:
            path = save_png(frame, capture_dir / SUBDIR, label, datetime.now(UTC))
        except (OSError, ValueError) as exc:
            log.warning(format_event("items_dump_failed", error=str(exc)))
            return
        log.info(format_event("items_dump", path=str(path)))

    return save


def describe(frame: Frame, cfg: ItemsConfig) -> list[str]:
    """What the readers see on one frame."""
    lines = [f"home buttons: {home_buttons(frame)}"]
    if bag_shown(frame):
        found = {name: find_slot(frame, name) for name in WITH_ICON}
        lines.append("backpack: " + ", ".join(
            f"{name}@{p.x},{p.y}" for name, p in found.items() if p is not None
        ))  # fmt: skip
    if dialog_shown(frame):
        lines.append(
            f"dialog: title={dialog_title(frame) or '?'} use={use_button(frame) is not None} "
            f"sell={sell_button(frame)}"
        )
    cards = read_bar(frame)
    if cards is not None:
        for attack in (False, True):
            facts = Facts(now=0.0, about_to_attack=attack, last_attack_done=attack)
            _, decisions = choose_treat(cfg, cards, facts)
            lines.append(f"treats ({'before an attack' if attack else 'village'}):")
            lines += [f"  {line}" for line in decisions]
        lines += [
            f"  card x={card.left} {'usable' if card.usable else 'active'} {card.kind or '?'}"
            for card in cards
            if not card.usable
        ]
    return lines


def read_files(paths: Sequence[Path], config: Config, cfg: ItemsConfig) -> list[str]:
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        lines.append(f"== {path.name}")
        lines += describe(decode_frame(raw, config.size, reject_blank=False), cfg)
    return lines


def format_result(result: ItemsResult) -> str:
    return (
        f"{result.what}: {result.status.value} taps={','.join(result.taps) or '-'} "
        f"({result.reason or '-'})"
    )


def cmd_items(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    cfg = items_config(getattr(args, "config", None))
    if args.read:
        print("\n".join(read_files(args.read, config, cfg)))
        return 0
    dump = dump_saver(config.capture.dir)
    used = potion_log(config.logging.dir)
    factory = make_flow_factory(
        config, classifier, cfg, sleep=sleep, clock=clock, dump=dump, potions=used
    )
    results: list[ItemsResult] = []
    with locked("using items"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)  # type: ignore[arg-type]
        if args.look:
            results.append(factory(device).look_bag())  # type: ignore[arg-type]
        else:
            frame = device.screenshot()  # type: ignore[attr-defined]
            facts = Facts(
                now=clock(),
                builders=read_fraction(frame, BUILDER_STRIP),
                about_to_attack=args.before_attack,
                last_attack_done=args.before_attack,
            )
            potions = ATTACK_POTIONS if args.before_attack else VILLAGE_POTIONS
            for item in potions:
                decision = potion_decision(cfg, item, facts, used.used_at(facts.now))
                print(f"{item}: {'use' if decision.use else 'keep'} ({decision.why})")
                if decision.use:
                    results.append(factory(device).use_item(item))  # type: ignore[arg-type]
                    if results[-1].status not in GOES_ON:
                        break
            if cfg.treats and all(r.status in GOES_ON for r in results):
                chooser = lambda cards: choose_treat(cfg, cards, facts)  # noqa: E731
                results.append(factory(device).use_treat(chooser))  # type: ignore[arg-type]
    for result in results:
        print("\n".join([format_result(result), *(f"  {line}" for line in result.lines)]))
    ok = all(r.status in GOES_ON for r in results)
    return 0 if ok else 1


def items_for_run(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> ItemsScheduler | None:
    """The scheduler of ``cocbot run`` when ``--items`` is given and ``[items] enabled``."""
    if not getattr(args, "items", False):
        return None
    cfg = items_config(getattr(args, "config", None))
    dump = dump_saver(config.capture.dir)
    return make_items(config, classifier, cfg, sleep=sleep, clock=clock, dump=dump)


def items_village_wrap(
    items: ItemsScheduler | None, farm: VillageWrap | None
) -> VillageWrap | None:
    """The farm's village wrapper with the items' inside it (chores, items, attack)."""
    if items is None:
        return farm
    if farm is None:
        return items.wrap
    outer = farm
    return lambda village: outer(items.wrap(village))
