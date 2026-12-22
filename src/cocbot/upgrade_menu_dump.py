"""Saving the looks of a menu page that was not read twice alike, to see later why.

When ``upgrade_menu_flow.MenuUpgrade`` reads no two looks in a row alike, the call is
aborted. The frames of those looks are written here, at half size, into one folder per
failure under ``<logs>/menu/`` (gitignored: full frames show player names). At most
``MAX_PER_RUN`` folders per process. Saving never raises: a full disk costs a warning.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import cv2

from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.upgrade")

SUBDIR = "menu"
SCALE = 0.5
MAX_PER_RUN = 10

# Takes the labelled frames of a failed read.
MenuDump = Callable[[list[tuple[str, Frame]]], None]

# Folders written by every dump of this process.
_saved: list[Path] = []


def save_menu_frames(frames: list[tuple[str, Frame]], directory: Path, now: datetime) -> list[Path]:
    """Write ``frames`` at ``SCALE`` into ``<directory>/<UTC time>/``; the paths written.
    Never raises."""
    paths: list[Path] = []
    folder = directory
    try:
        folder = directory / f"{now.astimezone(UTC):%Y%m%d-%H%M%S}"
        for number, (label, frame) in enumerate(frames, start=1):
            small = cv2.resize(frame, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
            paths.append(save_png(small, folder, label, now, sequence=number))
    except Exception as exc:  # noqa: BLE001 - saving must never cost the call
        log.warning(format_event("menu_frames_failed", error=" ".join(str(exc).split())))
        return paths
    log.info(format_event("menu_frames", count=len(paths), dir=str(folder)))
    return paths


def menu_dump_for(logs_dir: Path, max_per_run: int = MAX_PER_RUN) -> MenuDump:
    """The ``MenuUpgrade`` dump callback that saves into ``<logs_dir>/menu/``; every
    callback of the process shares the limit."""

    def dump(frames: list[tuple[str, Frame]]) -> None:
        if len(_saved) >= max_per_run or not frames:
            return
        folder = logs_dir / SUBDIR
        _saved.append(folder)
        save_menu_frames(frames, folder, datetime.now(UTC))

    return dump
