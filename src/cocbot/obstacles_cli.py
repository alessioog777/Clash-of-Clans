"""``cocbot obstacles``: one call of the obstacle routine from the village; ``--read
IMAGE ...``: what its readers see on saved frames (files only: no device, no input, no
lock). In ``cocbot run`` the routine is on when ``[obstacles] enabled``.

``cocbot obstacles`` ignores ``enabled`` and obeys ``[obstacles] dry_run`` (default true:
bars are read, "Remove" is never tapped) and the daily limit it shares with ``cocbot
run``. ``--dry-run`` sends nothing at all: the first tap is logged and the call ends.
``--limit`` caps this call below ``max_per_call``.
"""

import argparse
import contextlib
import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.collect import detect_bubbles
from cocbot.config import Config, find_root
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.handlers import DryRunDevice
from cocbot.items_cli import dump_saver
from cocbot.obstacles_bar import bar_problem, bar_shown, read_bar
from cocbot.obstacles_config import OBSTACLES_FILE, ObstaclesConfig, load_obstacles_config
from cocbot.obstacles_look import read_builder_strip
from cocbot.obstacles_result import FINE, ObstacleResult
from cocbot.obstacles_run import make_flow_factory, make_obstacles
from cocbot.obstacles_state import obstacle_log
from cocbot.obstacles_tap import obstacle_point_problem
from cocbot.obstacles_vision import KINDS, find_obstacles
from cocbot.screencap import decode_frame
from cocbot.supervisor import Handler, format_event
from cocbot.upgrade_run import UpgradeFiles, load_upgrade_files
from cocbot.upgrade_view import view_fit
from cocbot.village import read_resources
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.obstacles")

VillageWrap = Callable[[Handler], Handler]


def add_parsers(commands: argparse._SubParsersAction) -> None:
    obstacles = commands.add_parser(
        "obstacles", help="remove bushes, trunks and trees for gold or elixir by [obstacles] rules"
    )
    obstacles.add_argument(
        "--dry-run", action="store_true", help="log the first input instead of sending it"
    )
    obstacles.add_argument("--limit", type=int, metavar="N", help="remove at most N obstacles")
    obstacles.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print the obstacles and the bar the readers see on saved frames; sends nothing",
    )


def obstacles_config(config_path: Path | None) -> ObstaclesConfig:
    return load_obstacles_config(find_root(), config_path)


def describe(frame: Frame, files: UpgradeFiles, cfg: ObstaclesConfig) -> list[str]:
    """What the readers see on one frame."""
    collect = files.village.collect
    lines = [f"builders: {read_builder_strip(frame)}"]
    if bar_shown(frame):
        bar = read_bar(frame)
        hud = read_resources(frame, files.village.counters)
        verdicts = {
            kind: bar_problem(
                bar, kind, max_price=cfg.max_price_of(kind), storages=hud, reserve=cfg.reserve
            )
            for kind in KINDS
        }
        fits = [kind for kind, why in verdicts.items() if not why]
        lines.append(
            f"bar: title={bar.title or '?'} remove={bar.removes} price={bar.price} "
            f"resource={bar.resource or '-'} "
            + (f"removable as {','.join(fits)}" if fits else f"refused: {verdicts['bush']}")
        )
    else:
        lines.append("bar: nothing selected")
    fit = view_fit(frame, files.layout.view_probes)
    if not fit.ok:
        lines.append(f"view: {fit.reason}")
        return lines
    lines.append(f"view: scale={fit.scale} offset={fit.dx:.0f},{fit.dy:.0f}")
    found = find_obstacles(frame, fit, detect_bubbles(frame, collect))
    lines.append(f"{len(found)} obstacle(s):")
    for item in found:
        problem = obstacle_point_problem(item.point, collect.safe_region, collect.exclusions)
        lines.append(
            f"  {item.kind} at {item.point.x},{item.point.y} score={item.score:.2f} "
            f"{item.look} {problem or 'reachable'}"
        )
    return lines


def read_files(paths: Sequence[Path], config: Config, cfg: ObstaclesConfig) -> list[str]:
    files = load_upgrade_files(config)
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        lines.append(f"== {path.name}")
        lines += describe(decode_frame(raw, config.size, reject_blank=False), files, cfg)
    return lines


def format_result(result: ObstacleResult) -> list[str]:
    lines = [f"removed {i.title} ({i.kind}) for {i.price} {i.resource}" for i in result.removed] + [
        f"would remove {i.title} ({i.kind}) for {i.price} {i.resource}" for i in result.would
    ]
    taps = ",".join(result.taps) or "-"
    return [*lines, f"{result.status.value} taps={taps} ({result.reason or '-'})"]


def cmd_obstacles(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    cfg = obstacles_config(getattr(args, "config", None))
    if args.read:
        print("\n".join(read_files(args.read, config, cfg)))
        return 0
    limit = cfg.max_per_call if args.limit is None else args.limit
    if not 1 <= limit <= cfg.max_per_call:
        raise InputError(f"--limit must be 1..{cfg.max_per_call}, got {limit}")
    factory = make_flow_factory(
        config,
        classifier,
        cfg,
        load_upgrade_files(config),
        obstacle_log(config.logging.dir),
        save=dump_saver(config.capture.dir),
        sleep=sleep,
        clock=clock,
    )
    with locked("removing obstacles"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)  # type: ignore[arg-type]
        result = factory(device).run(limit)  # type: ignore[arg-type]
    print("\n".join(format_result(result)))
    return 0 if result.status in FINE else 1


def obstacles_village_wrap(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    farm: VillageWrap | None,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> VillageWrap | None:
    """The village wrapper of ``cocbot run`` with the obstacles outside everything in it
    (``farm``) when ``[obstacles] enabled``; else ``farm`` itself. Without the committed
    file they are off: an optional routine never keeps the farm from running."""
    if not (find_root() / OBSTACLES_FILE).is_file():
        log.warning(format_event("obstacles_off") + f" - {OBSTACLES_FILE.as_posix()} is missing")
        return farm
    cfg = obstacles_config(getattr(args, "config", None))
    save = dump_saver(config.capture.dir)
    routine = make_obstacles(config, classifier, cfg, save=save, sleep=sleep, clock=clock)
    if routine is None:
        return farm
    if farm is None:
        return routine.wrap
    inner = farm
    return lambda village: routine.wrap(inner(village))
