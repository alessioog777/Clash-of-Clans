"""``cocbot rewards``: one call of the rewards routine from the village; ``--read IMAGE
...``: what its readers see on saved frames (files only: no device, no input, no lock). In
``cocbot run`` the routine is on when ``[rewards] enabled``.

``cocbot rewards`` ignores ``enabled`` and obeys ``[rewards] dry_run`` (default true: the
screens are opened, read and closed, nothing is claimed) and the daily limit it shares with
``cocbot run``. ``--look`` is one such call whatever ``dry_run`` says; ``--dry-run`` sends
nothing at all: the first input is logged and the call ends.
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
from cocbot.handlers import DryRunDevice
from cocbot.items_cli import dump_saver
from cocbot.rewards_amount import cart_amounts
from cocbot.rewards_layout import CART_REFERENCE, PASS_BADGE, PROFILE_BADGE
from cocbot.rewards_result import FINE
from cocbot.rewards_run import make_flow_factory, make_rewards
from cocbot.rewards_state import reward_log
from cocbot.rewards_vision import (
    achievement_claims,
    badge,
    cart_button,
    chest_shown,
    continue_shown,
    find_cart,
    pass_claims,
    pass_shown,
    profile_shown,
)
from cocbot.screencap import decode_frame
from cocbot.supervisor import Handler
from cocbot.vision import ScreenClassifier

VillageWrap = Callable[[Handler], Handler]


def add_parsers(commands: argparse._SubParsersAction) -> None:
    rewards = commands.add_parser(
        "rewards", help="collect the loot cart, the pass and the achievements by [rewards] rules"
    )
    how = rewards.add_mutually_exclusive_group()
    how.add_argument(
        "--dry-run", action="store_true", help="log the first input instead of sending it"
    )
    how.add_argument(
        "--look", action="store_true", help="open, read and close the screens, claim nothing"
    )
    how.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the rewards readers see on saved frames; sends nothing",
    )


def describe(frame: Frame) -> list[str]:
    """What the readers see on one frame."""
    if pass_shown(frame):
        return [f"pass: {len(pass_claims(frame))} card(s) to claim"]
    if profile_shown(frame):
        return [f"profile: {len(achievement_claims(frame))} achievement(s) to claim"]
    if chest_shown(frame):
        return [f"chest: {chest_shown(frame)} tap(s) left"]
    if continue_shown(frame):
        return ["chest: opened, Continue"]
    lines = [
        f"badges: pass={badge(frame, PASS_BADGE)} profile={badge(frame, PROFILE_BADGE)}",
        f"loot cart: {find_cart(frame, CART_REFERENCE) is not None}",
    ]
    if cart_button(frame) is not None:
        lines.append(f"loot cart selected, at most: {cart_amounts(frame, CART_REFERENCE)}")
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


def cmd_rewards(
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
    if args.look:
        config = replace(config, rewards=replace(config.rewards, dry_run=True))
    memory, save = reward_log(config.logging.dir), dump_saver(config.capture.dir)
    factory = make_flow_factory(config, classifier, memory, save=save, sleep=sleep, clock=clock)
    with locked("collecting rewards"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)  # type: ignore[arg-type]
        result = factory(device).run()  # type: ignore[arg-type]
    print(
        f"rewards: {result.status.value} claimed={','.join(result.claimed) or '-'} "
        f"would={','.join(result.would) or '-'} taps={','.join(result.taps) or '-'} "
        f"({result.reason or '-'})"
    )
    return 0 if result.status in FINE else 1


def rewards_village_wrap(
    config: Config,
    classifier: ScreenClassifier,
    farm: VillageWrap | None,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> VillageWrap | None:
    """The village wrapper of ``cocbot run`` with the rewards outside everything in it
    (``farm``) when ``[rewards] enabled``; else ``farm`` itself."""
    save = dump_saver(config.capture.dir)
    routine = make_rewards(config, classifier, save=save, sleep=sleep, clock=clock)
    if routine is None:
        return farm
    if farm is None:
        return routine.wrap
    inner = farm
    return lambda village: routine.wrap(inner(village))
