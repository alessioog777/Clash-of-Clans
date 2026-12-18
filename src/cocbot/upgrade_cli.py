"""The command ``cocbot upgrade``: one wall upgrade with gold or elixir, ``--read`` a
saved frame, ``--read-menu`` saved frames of the builder menu, or ``--menu`` one call
of the builder-menu routine (``--decide-only``: read and decide, never buy)."""

import argparse
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

from cocbot.config import Config
from cocbot.errors import InputError, UpgradeConfigError, UpgradeError, VisionError
from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.handlers import DryRunDevice
from cocbot.screencap import decode_frame
from cocbot.upgrade import GOES_ON, UpgradeStatus
from cocbot.upgrade_layout import BUILDER_STRIP, SUPPORTED_RESOURCES
from cocbot.upgrade_menu_cli import format_result, read_menu_files, run_menu_once
from cocbot.upgrade_run import (
    UpgradeFiles,
    load_upgrade_files,
    make_upgrade,
    warn_missing_confirm_icons,
)
from cocbot.upgrade_view import view_fit
from cocbot.upgrade_vision import (
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
    wall_banner,
)
from cocbot.village import read_resources
from cocbot.vision import ScreenClassifier

# aborted, stuck, unverified, not_home: the call did not end as planned.
EXIT_UPGRADE_FAILED = 3
_FINE = GOES_ON | {UpgradeStatus.DRY_RUN}


def add_parsers(commands: argparse._SubParsersAction) -> None:
    upgrade = commands.add_parser(
        "upgrade",
        help="zoom the village out and spend a full gold or elixir storage on one wall upgrade",
    )
    upgrade.add_argument(
        "--dry-run",
        action="store_true",
        help="log the zoom-out and the first tap instead of sending them and stop",
    )
    upgrade.add_argument("--wall", metavar="NAME", help="use only this wall point of the layout")
    upgrade.add_argument(
        "--resource",
        choices=SUPPORTED_RESOURCES,
        help="pay with this resource (default: the fullest of upgrade.resources)",
    )
    upgrade.add_argument(
        "--read",
        type=Path,
        metavar="IMAGE",
        help="print the checks of a saved frame (view, banner, bar, dialog); sends nothing",
    )
    upgrade.add_argument(
        "--read-menu",
        type=Path,
        nargs="+",
        metavar="IMAGE",
        help="print the rows of saved builder-menu frames and their union; sends nothing",
    )
    upgrade.add_argument(
        "--menu",
        action="store_true",
        help="one upgrade chosen from the builder menu (buys only with [upgrade.menu]"
        " enabled = true and decide_only = false; otherwise it still opens, scrolls and"
        " closes the menu on the device, deciding only)",
    )
    upgrade.add_argument(
        "--decide-only",
        action="store_true",
        help="with --menu: read the list, log the decision and close the menu; buy nothing",
    )


def _yes(value: bool) -> str:
    return "yes" if value else "no"


def describe(
    frame: Frame, config: Config, classifier: ScreenClassifier, files: UpgradeFiles
) -> list[str]:
    """What the routine would see on ``frame``: every check, no input, for each resource
    of ``upgrade.resources``."""
    resources = config.upgrade.resources
    counters = read_resources(frame, files.village.counters)
    builders = read_fraction(frame, BUILDER_STRIP)
    view = view_fit(frame, files.layout.view_probes)
    banner = wall_banner(frame)
    where = (
        f"scale {view.scale:.3f}, offset {view.dx:+.1f},{view.dy:+.1f}, score {view.score:.3f}"
        if view.ok
        else view.reason
    )
    lines = [
        f"screen: {classifier.classify(frame).screen.value}",
        f"view_ok: {_yes(view.ok)} ({where})",
        f"wall banner: {_yes(banner.ok)} (score {banner.score:.3f})",
        f"builders: {'unknown' if builders is None else f'{builders[0]}/{builders[1]}'}",
    ]
    for name in resources:
        value = counters.get(name)
        lines.append(f"{name}: {'unknown' if value is None else value}")
    if view.ok:
        for wall in files.layout.walls:
            point = view.map(wall.point)
            lines.append(f"wall {wall.name} on this view: {point.x},{point.y}")
    for button in find_bar_buttons(frame):
        lines.append(
            f"bar button at {button.centre.x},{button.centre.y}: bg={button.bg} "
            f"icon={button.icon or '-'} price={'red' if button.price_red else 'white'} "
            + " ".join(f"{name}={_yes(button.eligible_for(name))}" for name in resources)
        )
    for name in resources:
        choice, why = eligible_button(frame, name)
        lines.append(
            f"bar choice {name}: none ({why})"
            if choice is None
            else f"bar choice {name}: {choice.centre.x},{choice.centre.y}"
        )
    if files.cost_cap is None:
        lines.append("dialog: not checked (upgrade.town_hall_level is 0)")
        return lines
    for name in resources:
        # The HUD counters are hidden behind the dialog: the storage check uses the
        # capacity.
        storage = config.farm.capacity(name) or None
        verdict = dialog_verdict(frame, name, cost_cap=files.cost_cap, storage=storage)
        price = "-" if verdict.price is None else verdict.price
        state = "ok" if verdict.ok else f"failed ({verdict.reason})"
        lines.append(f"dialog {name}: {state} price={price} cost_cap={files.cost_cap}")
    return lines


def cmd_upgrade(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    read_menu = getattr(args, "read_menu", None)
    if read_menu:
        print("\n".join(read_menu_files(read_menu, config.size, classifier)))
        return 0
    files = load_upgrade_files(config)
    if args.read is not None:
        try:
            raw = args.read.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {args.read}: {exc}") from exc
        frame = decode_frame(raw, config.size, reject_blank=False)
        print("\n".join(describe(frame, config, classifier, files)))
        return 0
    if files.cost_cap is None:
        raise UpgradeConfigError(
            "upgrade.town_hall_level: must be set (1..20) before cocbot upgrade can run"
        )
    menu = getattr(args, "menu", False)
    if getattr(args, "decide_only", False) and not menu:
        raise InputError("--decide-only: only with --menu")
    if menu and (args.wall is not None or getattr(args, "resource", None)):
        raise InputError("--menu: --wall and --resource are for the wall path")
    if menu:
        return _menu(args, config, classifier, files, connect, locked, sleep, clock)
    if args.wall is not None:
        try:
            files.layout.wall(args.wall)
        except UpgradeError as exc:
            raise InputError(f"--wall: {exc}") from exc
    if not classifier.has_definitions:
        raise VisionError(f"no screen definitions for {config.size} frames: nothing can be tapped")
    resource = getattr(args, "resource", None)
    warn_missing_confirm_icons((resource,) if resource else config.upgrade.resources)
    with locked("upgrading"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)
        upgrade = make_upgrade(
            config,
            classifier,
            device,
            files,
            sleep=sleep,
            clock=clock,
            wall=args.wall,
            resource=resource,
        )
        result = upgrade.run()
    with contextlib.suppress(OSError):
        print(
            f"{result.status.value}: price={result.price if result.price is not None else '-'} "
            f"spent={result.spent} wall={result.wall or '-'} taps={','.join(result.taps) or '-'} "
            f"resource={result.resource}"
        )
        if result.reason:
            failed = result.status not in _FINE
            print(result.reason, file=sys.stderr if failed else sys.stdout)
    return 0 if result.status in _FINE else EXIT_UPGRADE_FAILED


def _menu(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    files: UpgradeFiles,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if not classifier.has_definitions:
        raise VisionError(f"no screen definitions for {config.size} frames: nothing can be tapped")
    result = run_menu_once(
        config,
        classifier,
        files,
        connect,
        locked,
        decide_only=args.decide_only,
        dry_run=args.dry_run,
        sleep=sleep,
        clock=clock,
    )
    fine = result.status in _FINE
    with contextlib.suppress(OSError):
        print(format_result(result))
        if result.reason:
            print(result.reason, file=sys.stdout if fine else sys.stderr)
    return 0 if fine else EXIT_UPGRADE_FAILED
