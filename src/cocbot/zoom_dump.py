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
The zoomed out enemy village before the first tap on it goes to ``<captures>/enemy/``
(gitignored: it shows the player's name), at most ``ENEMY_MAX_PER_RUN`` files per process:
what the recognition of enemy buildings is measured on.
Saving never raises: a full disk costs a warning, not the battle.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

import cv2

from cocbot.attack_battle import Aim, BarDump, ZoomDump
from cocbot.attack_zap import Zap
from cocbot.battle_speed import SpeedDump
from cocbot.geometry import Frame
from cocbot.screencap import save_png
from cocbot.supervisor import format_event
from cocbot.unknown_dump import BAR_SUBDIR

log = logging.getLogger("cocbot.attack")

SUBDIR = "zoom"
SCALE = 0.5
MAX_PER_RUN = 10
SPEED_SUBDIR = "speed"
SPEED_MAX_PER_RUN = 6
BAR_MAX_PER_RUN = 20
ENEMY_SUBDIR = "enemy"
ENEMY_MAX_PER_RUN = 20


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


def enemy_dump_for(captures_dir: Path, max_per_run: int = ENEMY_MAX_PER_RUN) -> Aim:
    """An aim of ``Battle`` that saves the village it is shown and names no target."""
    saved: list[Path] = []

    def aim(frame: Frame, _spells: dict[str, int]) -> list[Zap]:
        if len(saved) < max_per_run:
            try:
                now = datetime.now(UTC)
                saved.append(save_png(frame, captures_dir / ENEMY_SUBDIR, "village", now))
            except (OSError, ValueError, cv2.error) as exc:
                why = " ".join(str(exc).split())
                log.warning(format_event("attack_enemy_frame_failed", error=why))
            else:
                log.info(format_event("attack_enemy_frame", path=str(saved[-1])))
        return []

    return aim
