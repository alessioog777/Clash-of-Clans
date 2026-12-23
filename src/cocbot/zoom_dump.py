"""Saving the views of a failed zoom-out proof, to see later why it failed; and the
unknown looks of the speed button of a battle, to cut a template from later.

When ``attack_battle.Battle`` cannot prove that the enemy village is zoomed out, nothing
is deployed and the battle is ended for free. The frames it compared (the view at rest
after every wheel turn, or the last three looks of a view that did not come to rest) are
written here, at half size, into one folder per failed proof under ``<logs>/zoom/``
(gitignored: full frames show player names). At most ``MAX_PER_RUN`` folders per process.
The looks of the speed button go to ``<logs>/speed/`` at full size, at most
``SPEED_MAX_PER_RUN`` folders per process.
When a step of the plan ends because its card was not readable, the troop bar of the last
look (rows 600 to 750, full width: cards only, no names) goes to ``<captures>/battle/``
(gitignored), at most ``BAR_MAX_PER_RUN`` files per process.
With ``attack.save_enemy_villages`` (off by default) the untouched picture of every attacked
village, zoomed out and before the first deployment, goes to ``<captures>/enemy/``
(gitignored) at full size, at most ``attack.save_enemy_max`` files per process.
Saving never raises: a full disk costs a warning, not the battle.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

import cv2

from cocbot.attack_battle import BarDump, VillageDump, ZoomDump
from cocbot.battle_speed import SpeedDump
from cocbot.config import Config
from cocbot.errors import BotError
from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

SUBDIR = "zoom"
SCALE = 0.5
MAX_PER_RUN = 10
SPEED_SUBDIR = "speed"
SPEED_MAX_PER_RUN = 6
BAR_SUBDIR = "battle"
BAR_MAX_PER_RUN = 20
ENEMY_SUBDIR = "enemy"


def save_zoom_frames(
    frames: list[tuple[str, Frame]],
    directory: Path,
    now: datetime,
    *,
    scale: float = SCALE,
    event: str = "attack_zoom_frames",
) -> list[Path]:
    """Write ``frames`` at ``scale`` into ``<directory>/<UTC time>/``; the paths written.
    Never raises."""
    folder = directory / f"{now.astimezone(UTC):%Y%m%d-%H%M%S}"
    paths: list[Path] = []
    try:
        for number, (label, frame) in enumerate(frames, start=1):
            if scale != 1:
                frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            paths.append(save_png(frame, folder, label, now, sequence=number))
    except (OSError, ValueError, cv2.error) as exc:
        log.warning(format_event(f"{event}_failed", error=" ".join(str(exc).split())))
        return paths
    log.info(format_event(event, count=len(paths), dir=str(folder)))
    return paths


def zoom_dump_for(logs_dir: Path, max_per_run: int = MAX_PER_RUN) -> ZoomDump:
    """The ``Battle`` dump callback that saves into ``<logs_dir>/zoom/``."""
    saved: list[int] = []

    def dump(frames: list[tuple[str, Frame]]) -> None:
        if len(saved) >= max_per_run or not frames:
            return
        saved.append(len(frames))
        save_zoom_frames(frames, logs_dir / SUBDIR, datetime.now(UTC))

    return dump


def speed_dump_for(logs_dir: Path, max_per_run: int = SPEED_MAX_PER_RUN) -> SpeedDump:
    """The ``SpeedUp`` dump callback: full size into ``<logs_dir>/speed/``."""
    saved: list[int] = []

    def dump(frames: list[tuple[str, Frame]]) -> None:
        if len(saved) >= max_per_run or not frames:
            return
        saved.append(len(frames))
        save_zoom_frames(
            frames,
            logs_dir / SPEED_SUBDIR,
            datetime.now(UTC),
            scale=1.0,
            event="attack_speed_frames",
        )

    return dump


def bar_dump_for(captures_dir: Path, max_per_run: int = BAR_MAX_PER_RUN) -> BarDump:
    """The ``Battle`` bar dump callback: the crop into ``<captures_dir>/battle/``."""
    saved: list[Path] = []

    def dump(unit: str, bar: Frame) -> None:
        if len(saved) >= max_per_run:
            return
        now = datetime.now(UTC)
        try:
            saved.append(save_png(bar, captures_dir / BAR_SUBDIR, f"bar_{unit}", now))
        except (OSError, ValueError, cv2.error) as exc:
            log.warning(format_event("attack_bar_frame_failed", error=" ".join(str(exc).split())))
            return
        log.info(format_event("attack_bar_frame", unit=unit, path=str(saved[-1])))

    return dump


def village_dump_for(config: Config) -> VillageDump | None:
    """The ``Battle`` village dump callback into ``<captures>/enemy/``; None: switched off."""
    if not config.attack.save_enemy_villages:
        return None
    directory = config.capture.dir / ENEMY_SUBDIR
    saved: list[Path] = []

    def dump(frame: Frame) -> None:
        if len(saved) >= config.attack.save_enemy_max:
            return
        try:
            saved.append(save_png(frame, directory, "enemy", datetime.now(UTC)))
        except (OSError, ValueError, BotError, cv2.error) as exc:
            error = " ".join(str(exc).split())
            log.warning(format_event("attack_village_frame_failed", error=error))
            return
        log.info(format_event("attack_village_frame", path=str(saved[-1])))

    return dump
