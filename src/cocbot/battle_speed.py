"""The speed button of a running battle: find it, and tap it so the battle runs faster.

From about one minute left on the battle clock the game shows a green button "1x" on the
right edge of the map (captures/en/atk2: not at 1m 2s, there at 1m 0s, gone once the
battle is won). The first live battle with it (2026-12-21) showed what a tap does: "1x"
turns into "4x", and a tap on "4x" turns it back into "1x" (no "2x" was seen). Hence:

* the button is found by its picture (``battle/speed_1x.png``, ``battle/speed_4x.png``)
  inside the region of ``config/battle.toml`` [speed], with a strict score: no other
  green thing of a battle (the bushes around the map) comes near it, and no other screen
  is looked at;
* ``speed_2x.png`` may be added beside them; a missing file is a look nobody knows yet
  ("unknown" when the place of the last known look still shows a green button of the
  same shape, else nothing);
* ``SpeedUp`` taps "1x" (and "2x") until the look is "4x", and never taps "4x": it judges
  the first look at least ``SETTLE_S`` after every tap (counted from the input itself),
  saves an unknown look (the search region and the whole frame) for a later template,
  taps an unknown look again only while it is that green button, and stops at "4x", when
  the button is gone, or after ``max_taps`` taps (``MAX_SPEED_TAPS`` at most);
* the taps also stop after ``MAX_CHANGES`` taps that changed the look (1x -> 2x -> 4x):
  two unknown looks cannot be told apart, so a tap on an unknown look counts as a change.
  A look that comes back to "1x" after a change gets one more tap (within ``max_taps``),
  then the taps stop.

Every tap goes through ``AttackTapper.speed``; nothing here sends input.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from cocbot.battle_layout import SpeedSettings
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.images import read_image
from cocbot.state import Screen
from cocbot.supervisor import format_event

if TYPE_CHECKING:
    from cocbot.attack_tap import AttackTapper, Sight

log = logging.getLogger("cocbot.attack")

# The looks of the button, by name; "1x" and "4x" were seen.
LOOKS = ("1x", "2x", "4x")
KNOWN_LOOK = "1x"
FAST_LOOK = "4x"
UNKNOWN = "unknown"
TEMPLATE = "battle/speed_{look}.png"
# Normalised correlation of a look with its picture: the real button scores 1.00, the
# bushes behind it and every other frame of captures/en at most 0.48.
MIN_SCORE = 0.85
# A green button of the same shape: of the pixels around its label (the label left out)
# at least this share is light green, and they are smooth (mean absolute Laplacian at
# most ``MAX_ROUGHNESS``). Measured: the button 0.76 and 7.2; the bushes 0.02 and 45;
# every other frame of captures/en at most 0.46 (and then rough).
GREEN_HUE = (30, 55)
GREEN_MIN_SAT = 120
GREEN_MIN_VAL = 150
MIN_GREEN_SHARE = 0.6
MAX_ROUGHNESS = 15.0
# The label of the template, left out of the green check (rows, columns).
LABEL_ROWS = (8, 52)
LABEL_COLS = (7, 50)
# A look is judged this long after a tap at the earliest, in seconds.
SETTLE_S = 0.5
# Taps that changed the look before the taps stop: 1x -> 2x -> 4x.
MAX_CHANGES = 2
# Screens of a running battle (the red button says "Surrender" or "End Battle").
SPEED_SCREENS = frozenset({Screen.BATTLE, Screen.BATTLE_ACTIVE})
# Takes an unknown look, by label ("button": the search region, "frame"); must not raise.
SpeedDump = Callable[[list[tuple[str, Frame]]], None]


@dataclass(frozen=True)
class SpeedLooks:
    """The pictures of the button, by look; "1x" always."""

    templates: Mapping[str, np.ndarray]


@dataclass(frozen=True)
class SpeedSeen:
    """What the region shows: a look of ``LOOKS``, ``UNKNOWN`` or None (no button)."""

    look: str | None
    rect: Region | None = None
    score: float = 0.0

    @property
    def center(self) -> Point | None:
        if self.rect is None:
            return None
        return Point(self.rect.x + self.rect.w // 2, self.rect.y + self.rect.h // 2)


def load_speed_looks(templates_dir: Path) -> SpeedLooks:
    """The pictures that exist; raises ``VisionError`` without the one of "1x"."""
    templates: dict[str, np.ndarray] = {}
    for look in LOOKS:
        path = templates_dir / TEMPLATE.format(look=look)
        if not path.is_file():
            continue
        picture = read_image(path, cv2.IMREAD_COLOR)
        if picture is None:
            raise VisionError(f"speed button picture not readable: {path}")
        templates[look] = picture
    if KNOWN_LOOK not in templates:
        raise VisionError(f"speed button picture not found: {templates_dir / TEMPLATE}")
    return SpeedLooks(templates)


def find_speed(frame: Frame, region: Region, looks: SpeedLooks) -> SpeedSeen:
    """The best look inside ``region`` with at least ``MIN_SCORE``; else no button (with
    the best score that was found)."""
    crop = region.crop(frame)
    best = SpeedSeen(None)
    for look, picture in looks.templates.items():
        height, width = picture.shape[:2]
        if crop.shape[0] < height or crop.shape[1] < width:
            continue
        scores = cv2.matchTemplate(crop, picture, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score <= best.score:
            continue
        rect = Region(region.x + x, region.y + y, width, height)
        best = SpeedSeen(look, rect, score) if score >= MIN_SCORE else SpeedSeen(None, None, score)
    return best


def green_button(frame: Frame, rect: Region) -> bool:
    """Whether ``rect`` (where a known look was found) shows a smooth light green button
    around its label, as "1x" does."""
    crop = rect.crop(frame)
    if crop.shape[0] < LABEL_ROWS[1] or crop.shape[1] < LABEL_COLS[1]:
        return False
    around = np.ones(crop.shape[:2], bool)
    around[LABEL_ROWS[0] : LABEL_ROWS[1], LABEL_COLS[0] : LABEL_COLS[1]] = False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[around]
    green = (
        (hsv[:, 0] >= GREEN_HUE[0])
        & (hsv[:, 0] <= GREEN_HUE[1])
        & (hsv[:, 1] >= GREEN_MIN_SAT)
        & (hsv[:, 2] >= GREEN_MIN_VAL)
    )
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    rough = float(np.abs(cv2.Laplacian(grey, cv2.CV_32F))[around].mean())
    return float(green.mean()) >= MIN_GREEN_SHARE and rough <= MAX_ROUGHNESS


class SpeedUp:
    """One instance per battle; ``see`` takes every look of the wait for its end."""

    def __init__(
        self, tapper: "AttackTapper", settings: SpeedSettings, dump: SpeedDump | None = None
    ) -> None:
        self._tapper = tapper
        self._settings = settings
        self._dump = dump
        self.taps = 0
        # Taps whose look after them differed from the look they were sent on.
        self.changes = 0
        self._tapped_at: float | None = None
        self._tapped_look: str | None = None
        self._judged = True
        # The look came back to "1x": one more tap on "1x", then no more.
        self._last = False
        self._done = not settings.enabled or settings.max_taps == 0

    def see(self, sight: "Sight") -> None:
        if self._done or sight.screen not in SPEED_SCREENS or sight.dimmed is not False:
            return
        if not self._tapper.committed:
            return
        seen = self._tapper.speed_look(sight.frame)
        if not self._judged:
            if self._tapped_at is not None and sight.at - self._tapped_at < SETTLE_S:
                return
            self._judge(seen, sight)
            if self._done:
                return
        if self.taps >= self._settings.max_taps:
            self._done = True
            return
        if self._last:
            allowed = {KNOWN_LOOK}
        else:
            allowed = {KNOWN_LOOK, "2x"} | ({UNKNOWN} if self.changes else set())
        if seen.look not in allowed:
            return
        if (
            self._tapped_at is not None
            and sight.at - self._tapped_at < self._settings.min_interval_s
        ):
            return
        outcome = self._tapper.speed(frozenset(allowed))
        if outcome.sent:
            # The time and look of the input itself, not of the first look before it.
            record = self._tapper.taps[-1]
            self.taps += 1
            self._tapped_at = record.at
            self._tapped_look = record.target
            self._judged = False

    def _judge(self, seen: SpeedSeen, sight: "Sight") -> None:
        """The first look after a tap."""
        self._judged = True
        look = seen.look or "gone"
        if seen.look is None:
            log.info(format_event("attack_speed", look=look, taps=self.taps))
            self._done = True
            return
        if seen.look == self._tapped_look and seen.look != UNKNOWN:
            log.info(format_event("attack_speed", look=look, taps=self.taps, effect="none"))
            return
        if seen.look == UNKNOWN and self._dump is not None:
            self._dump(
                [("button", self._settings.region.crop(sight.frame)), ("frame", sight.frame)]
            )
        if seen.look == KNOWN_LOOK:
            # Back to "1x" after a change: one more tap shows the other look.
            log.info(format_event("attack_speed", look=look, taps=self.taps, effect="back"))
            self._done = self._last
            self._last = True
            return
        self.changes += 1
        log.info(
            format_event(
                "attack_speed", look=look, taps=self.taps, effect="changed", changes=self.changes
            )
        )
        if seen.look == FAST_LOOK or self.changes >= MAX_CHANGES or self._last:
            self._done = True
