"""``cocbot research``: one call of the lab research routine; ``--read IMAGE ...``: what
the lab tab's reader sees on saved frames (files only: no device, no input, no lock);
and the ``--research`` flag of ``cocbot run`` (off by default; with it the routine still
does nothing until ``[research] enabled = true``).

``cocbot research`` runs whatever ``enabled`` says, as ``[research] dry_run`` says:
with ``dry_run = true`` (the default) the chosen row is tapped, its research dialog is
checked, ``research_would_confirm`` logged and the dialog closed: nothing is paid. With
``dry_run = false`` its green confirm is tapped once and the payment proven.
``--dry-run`` sends nothing at all: every input is logged and the call ends after the
first one.
"""

import argparse
import contextlib
import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.config import Config, find_root
from cocbot.errors import InputError
from cocbot.geometry import Frame, Size
from cocbot.handlers import DryRunDevice
from cocbot.research_choose import research_listing
from cocbot.research_config import ResearchConfig, load_research_config
from cocbot.research_flow import ResearchResult
from cocbot.research_layout import TAB_NAMES
from cocbot.research_run import make_research, make_research_call, warn_unreadable
from cocbot.research_vision import read_lab, read_research_page, shown_tab
from cocbot.screencap import decode_frame
from cocbot.supervisor import Handler
from cocbot.upgrade_menu_cli import format_row
from cocbot.upgrade_menu_dump import menu_dump_for
from cocbot.upgrade_result import GOES_ON, UpgradeStatus
from cocbot.upgrade_run import capture_saver, load_upgrade_files
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.research")

VillageWrap = Callable[[Handler], Handler]


def add_parsers(commands: argparse._SubParsersAction) -> None:
    research = commands.add_parser(
        "research", help="one lab research chosen from the builder menu's lab tab"
    )
    research.add_argument(
        "--dry-run", action="store_true", help="log the inputs instead of sending them"
    )
    research.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the lab tab's reader sees on saved frames; sends nothing",
    )


def add_run_flag(run: argparse.ArgumentParser) -> None:
    run.add_argument(
        "--research",
        action="store_true",
        help="also start lab research by [research] (config/research.toml; off by default)",
    )


def research_config(config_path: Path | None) -> ResearchConfig:
    return load_research_config(find_root(), config_path)


def describe_lab(frames: Sequence[tuple[str, Frame]]) -> list[str]:
    """The tab, the lab's counter and the rows of every frame, then their union."""
    lines: list[str] = []
    pages = []
    for name, frame in frames:
        lines.append(f"== {name}")
        tab = shown_tab(frame)
        lines.append(f"tab: {'none' if tab is None else TAB_NAMES.get(tab, str(tab))}")
        lab = read_lab(frame)
        lines.append(f"lab: {'unknown' if lab is None else '/'.join(map(str, lab))}")
        page = read_research_page(frame)
        if page is None:
            lines.append("lab tab: not open (or dimmed or covered)")
            continue
        lines += [
            f"{format_row(row)} [{section or '-'}]"
            for row, section in zip(page.rows, page.sections, strict=True)
        ]
        pages.append(page)
    if len(pages) > 1:
        listing = research_listing(pages)
        lines.append(f"== union of {len(pages)} pages: {listing.reason}")
        lines += [format_row(row) for row in listing.rows]
    return lines


def read_lab_files(paths: Sequence[Path], size: Size) -> list[str]:
    frames = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        frames.append((path.name, decode_frame(raw, size, reject_blank=False)))
    return describe_lab(frames)


def format_result(result: ResearchResult) -> str:
    price = "-" if result.price is None else result.price
    lab = "-" if result.lab is None else "/".join(map(str, result.lab))
    return (
        f"{result.status.value}: item={result.item or '-'} price={price} "
        f"pay={result.pay or '-'} lab={lab} next={result.next_screen or '-'} "
        f"paid={'yes' if result.paid else 'no'} "
        f"taps={','.join(result.taps) or '-'} ({result.reason or '-'})"
    )


def cmd_research(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    if args.read:
        print("\n".join(read_lab_files(args.read, config.size)))
        return 0
    cfg = research_config(getattr(args, "config", None))
    files = load_upgrade_files(config)
    warn_unreadable(cfg)
    with locked("researching"):
        device = connect()
        if args.dry_run:
            device = DryRunDevice(device)
        call = make_research_call(
            config, classifier, device, files, cfg,  # type: ignore[arg-type]
            sleep=sleep, clock=clock,
            capture=capture_saver(config.capture.dir),
            dump=menu_dump_for(config.logging.dir),
        )  # fmt: skip
        result = call.run()
    print(format_result(result))
    return 0 if result.status in GOES_ON or result.status is UpgradeStatus.DRY_RUN else 1


def research_village_wrap(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    farm: VillageWrap | None,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> VillageWrap | None:
    """The village wrapper of ``cocbot run``: the farm's (``farm``) with research inside
    it when ``--research`` is given and ``[research] enabled``; else ``farm`` itself."""
    if not getattr(args, "research", False):
        return farm
    cfg = research_config(getattr(args, "config", None))
    research = make_research(config, classifier, cfg, sleep=sleep, clock=clock)
    if research is None:
        return farm
    if farm is None:
        return research.wrap
    outer = farm
    return lambda village: outer(research.wrap(village))
