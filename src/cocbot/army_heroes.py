"""The heroes of the My Army tab: a hero that is being upgraded is swapped for an idle one.

A recipe brings its heroes along, also one that is being upgraded and cannot fight: its
column is grey with a hammer badge (``army/hero_upgrading.png``) and the heroes counter
shows a red "!" (``army/heroes_warn.png``). A tap on that column opens the "Select Hero"
popover (``army/hero_select.png``): the hero of the slot with its equipment at the top,
below it a row of hero tiles with check boxes. An idle hero shows its face in colour
(``army/hero_<name>.png``, best first in ``HERO_ORDER``; a grey face is locked or being
upgraded and never matches) above an empty box. The tile of the first idle hero is tapped,
its box must turn green and the "!" must go, then the popover is closed by a tap on the
empty floor of the window (``army_layout.CLOSE_PICK``). Nothing else of the popover (the
equipment, the info buttons) and nothing else of the tab is ever tapped.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import cv2
import numpy as np

from cocbot.army_layout import CLOSE_PICK, HERO_COLUMN_AREA, HERO_COLUMNS, contains, hero_column_tap
from cocbot.army_tap import ArmyTapper
from cocbot.config import ScoutConfig
from cocbot.geometry import Frame, Point, Region
from cocbot.supervisor import format_event
from cocbot.vision import Template, load_template, match_in_region

log = logging.getLogger("cocbot.army")

HERO_ORDER = ("king", "queen", "minion_prince", "warden")
# Where the badges are searched: the top of the three columns, the heroes counter.
BADGE_ROW = Region(78, 226, 336, 44)
WARN_AREA = Region(78, 194, 110, 32)
# The left edge of the first column and the width of one column (with its gap).
COLUMN_X = 80
COLUMN_STEP = 110
# Where the title of the popover may lie (it follows the column it was opened for).
SELECT_AREA = Region(200, 150, 560, 60)
# The row of hero tiles relative to the matched title.
TILES_OFFSET = Point(-125, 124)
TILES_SIZE = (360, 100)
# The check box below a matched face: its inner square, and the tap at its centre.
BOX_OFFSET = Point(11, 35)
BOX_SIZE = 20
PICK_OFFSET = Point(21, 45)
MIN_SCORE = 0.9
MAX_DIFF = 16.0
FACE_MIN_SCORE = 0.85
FACE_MAX_DIFF = 25.0
# The "!" counts as gone below this score (the popover dims it a little).
GONE_SCORE = 0.6
# A box: its inner square is light (empty) or partly green (ticked).
BOX_LIGHT = 200
BOX_EMPTY = 0.9
BOX_TICKED = 0.2


class HeroOutcome(StrEnum):
    # No column showed the hammer badge.
    READY = "ready"
    SWAPPED = "swapped"
    # The popover listed no idle hero of HERO_ORDER: it was closed again.
    NO_IDLE = "no_idle"
    FAILED = "failed"


@dataclass(frozen=True)
class HeroVision:
    upgrading: Template
    warn: Template
    select: Template
    # Hero name -> its idle face in the popover, in the order of HERO_ORDER.
    faces: Mapping[str, Template]


def load_hero_vision(templates_dir: Path) -> HeroVision:
    directory = templates_dir / "army"
    faces = {
        name: load_template(directory / f"hero_{name}.png")
        for name in HERO_ORDER
        if (directory / f"hero_{name}.png").is_file()
    }
    return HeroVision(
        load_template(directory / "hero_upgrading.png"),
        load_template(directory / "heroes_warn.png"),
        load_template(directory / "hero_select.png"),
        faces,
    )


def _find(
    frame: Frame, template: Template, region: Region, score: float, diff: float
) -> Point | None:
    match = match_in_region(frame, template, region)
    if match.score < score:
        return None
    height, width = template.image.shape[:2]
    at = match.location
    patch = frame[at.y : at.y + height, at.x : at.x + width]
    if float(cv2.absdiff(patch, template.image).mean()) > diff:
        return None
    return at


def upgrading_column(frame: Frame, vision: HeroVision) -> int | None:
    """The column (0..2) whose hero is being upgraded; None: none."""
    at = _find(frame, vision.upgrading, BADGE_ROW, MIN_SCORE, MAX_DIFF)
    if at is None:
        return None
    column = (at.x - COLUMN_X) // COLUMN_STEP
    return column if 0 <= column < HERO_COLUMNS else None


def warned(frame: Frame, vision: HeroVision) -> bool:
    """Whether the heroes counter shows its red "!"."""
    return _find(frame, vision.warn, WARN_AREA, MIN_SCORE, MAX_DIFF) is not None


def warn_gone(frame: Frame, vision: HeroVision) -> bool:
    return match_in_region(frame, vision.warn, WARN_AREA).score < GONE_SCORE


def picker(frame: Frame, vision: HeroVision) -> Point | None:
    """Where the title of the "Select Hero" popover lies; None: not open."""
    return _find(frame, vision.select, SELECT_AREA, MIN_SCORE, MAX_DIFF)


def tiles(title: Point) -> Region:
    return Region(title.x + TILES_OFFSET.x, title.y + TILES_OFFSET.y, *TILES_SIZE)


def box_state(frame: Frame, face: Point) -> str | None:
    """The box below the face at ``face``: "empty", "ticked" or None."""
    box = Region(face.x + BOX_OFFSET.x, face.y + BOX_OFFSET.y, BOX_SIZE, BOX_SIZE)
    pixels = box.crop(frame).reshape(-1, 3).astype(np.int16)
    if len(pixels) != BOX_SIZE * BOX_SIZE:
        return None
    blue, green, red = pixels.T
    if float(np.mean(pixels.min(axis=1) > BOX_LIGHT)) >= BOX_EMPTY:
        return "empty"
    if float(np.mean((green > red + 40) & (green > blue + 40))) >= BOX_TICKED:
        return "ticked"
    return None


def face_at(frame: Frame, vision: HeroVision, name: str, title: Point) -> Point | None:
    """Where the colour face of ``name`` lies in the tile row of the popover."""
    row = tiles(title)
    if row.x < 0 or row.x + row.w > frame.shape[1] or row.y + row.h > frame.shape[0]:
        return None
    return _find(frame, vision.faces[name], row, FACE_MIN_SCORE, FACE_MAX_DIFF)


def idle_hero(frame: Frame, vision: HeroVision, title: Point) -> tuple[str, Point] | None:
    """The best idle hero of the popover and its face; None: none."""
    for name in vision.faces:
        face = face_at(frame, vision, name, title)
        if face is not None and box_state(frame, face) == "empty":
            return name, face
    return None


def pick_tap(face: Point) -> Point:
    return Point(face.x + PICK_OFFSET.x, face.y + PICK_OFFSET.y)


class HeroFix:
    """Swaps the upgrading hero of the My Army tab; every tap goes through ``tapper``."""

    def __init__(
        self,
        tapper: ArmyTapper,
        vision: HeroVision,
        timing: ScoutConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._tapper = tapper
        self._vision = vision
        self._timing = timing
        self._sleep = sleep
        self._clock = clock
        self.hero: str | None = None

    def run(self) -> HeroOutcome:
        vision = self._vision
        column = self._steady(lambda frame: upgrading_column(frame, vision))
        if column is None:
            return HeroOutcome.READY
        log.info(format_event("army_hero_upgrading", column=column + 1))
        try:
            outcome = self._swap(column)
        finally:
            closed = self._close()
        if outcome is HeroOutcome.SWAPPED and not (closed and self._fixed()):
            log.warning(format_event("army_hero_unconfirmed", hero=self.hero))
            outcome = HeroOutcome.FAILED
        return outcome

    def _fixed(self) -> bool:
        """Whether the tab shows no upgrading hero and no "!" any more."""
        vision = self._vision
        read = self._steady(lambda f: (upgrading_column(f, vision), warn_gone(f, vision)))
        return read == (None, True)

    def _steady(self, read: Callable[[Frame], object]) -> object:
        """What two looks in a row agree on (None when they never do)."""
        previous: object = object()
        for _ in range(4):
            frame, _ = self._tapper.look()
            value = read(frame)
            if value == previous:
                return value
            previous = value
            self._sleep(self._timing.poll_interval_s)
        return None

    def _step(
        self,
        name: str,
        point: Point,
        still: Callable[[Frame], bool],
        done: Callable[[Frame], bool],
        *,
        popover: bool,
    ) -> bool:
        """Tap until ``done`` shows (True) or the tries are used up."""
        for _ in range(1 + self._timing.tap_retries):
            if self._tapper.tap_hero(name, point, still, popover=popover):
                deadline = self._clock() + self._timing.react_timeout_s
                while self._clock() < deadline:
                    self._sleep(self._timing.poll_interval_s)
                    frame, _ = self._tapper.look()
                    if done(frame):
                        return True
            else:
                self._sleep(self._timing.poll_interval_s)
            log.warning(format_event("army_tap_ignored", button=name))
        return False

    def _swap(self, column: int) -> HeroOutcome:
        vision = self._vision
        point = hero_column_tap(column)
        if not contains(HERO_COLUMN_AREA, point):
            return HeroOutcome.FAILED

        def busy(frame: Frame) -> bool:
            return upgrading_column(frame, vision) == column and picker(frame, vision) is None

        opened = self._step(
            "hero_column", point, busy, lambda f: picker(f, vision) is not None, popover=False
        )
        if not opened:
            return HeroOutcome.FAILED
        frame, _ = self._tapper.look()
        title = picker(frame, vision)
        found = idle_hero(frame, vision, title) if title is not None else None
        if title is None or found is None:
            log.info(format_event("army_hero_none", column=column + 1))
            return HeroOutcome.NO_IDLE if title is not None else HeroOutcome.FAILED
        name, face = found

        def offered(frame: Frame) -> bool:
            now = picker(frame, vision)
            seen = face_at(frame, vision, name, title) if now == title else None
            return seen == face and box_state(frame, face) == "empty"

        def ticked(frame: Frame) -> bool:
            return box_state(frame, face) == "ticked" and warn_gone(frame, vision)

        if not self._step("hero_pick", pick_tap(face), offered, ticked, popover=True):
            log.warning(format_event("army_hero_unconfirmed", hero=name))
            return HeroOutcome.FAILED
        self.hero = name
        return HeroOutcome.SWAPPED

    def _close(self) -> bool:
        """Close the popover when it is open; True when it is shut."""
        vision = self._vision
        frame, _ = self._tapper.look()
        if picker(frame, vision) is None:
            return True

        def open_(frame: Frame) -> bool:
            return picker(frame, vision) is not None

        if self._step("hero_close", CLOSE_PICK, open_, lambda f: not open_(f), popover=True):
            return True
        log.warning(format_event("army_hero_popover_open"))
        return False
