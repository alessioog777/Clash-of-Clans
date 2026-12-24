"""The siege card of a filled clan castle, and the small window that changes it. Pure.

With troops in the clan castle the siege card starts as the clan castle's banner and shows
a green button with two arrows at its lower right. That button opens the window "Change
Troops" above the card: one card per choice (the banner, the siege machines of the army),
lit, over a frame that is dimmed. Seen on 2026-12-24 with the Battle Blimp as the only
siege machine. Everything here is found by its picture, or it is not there.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.dimming import FRAME_SIZE, is_dimmed
from cocbot.geometry import Frame, Point, Region
from cocbot.troop_bar_layout import SlotKind, UnitIcon
from cocbot.vision import Template, _mean_abs_diff, load_template, match_in_region

BANNER = "clan_banner"
BLIMP = "battle_blimp"

# The left part of the green button (the key hint may cover its lower right corner), where
# it is searched, relative to the place of the card (the button is the same distance from
# the card's corner on every card), and where it is tapped, relative to the picture.
ARROWS = "siege/swap_arrows.png"
ARROWS_AREA = Region(28, 62, 48, 41)
ARROWS_TAP = Point(20, 11)
# 1.00 on an untouched and 0.90 on a selected card, 0.68 at most on a card in the other form.
ARROWS_MIN_SCORE = 0.85
ARROWS_MAX_DIFF = 30.0
# A selected card is drawn this much larger.
SELECTED_SCALE = 1.065
# The title of the window. The map shines through around its letters, so only what is
# almost white is compared: nothing else of a dimmed frame is.
TITLE = "siege/change_troops.png"
TITLE_AREA = Region(100, 455, 1000, 45)
TITLE_WHITE = 200
TITLE_MIN_SCORE = 0.85
# Where the cards of the choices lie, relative to the title: at most six side by side.
CHOICES_AREA = Region(-10, 25, 520, 115)
# The picture of a siege machine is that of its card in the bar, a little lighter here
# (difference 14.7 measured; a dimmed copy of it has far more).
CHOICE_MIN_SCORE = 0.90
CHOICE_MAX_DIFF = 25.0
# Where a choice is tapped, relative to its card (77 pixels wide).
CHOICE_TAP = Point(38, 38)


@dataclass(frozen=True)
class SiegeLooks:
    # The green button, on an untouched and on a selected card.
    arrows: tuple[Template, Template]
    # Black and white (``_white``).
    title: Template


def _white(image: Frame) -> Frame:
    light = (image.min(axis=2) >= TITLE_WHITE).astype(np.uint8) * 255
    return cv2.cvtColor(light, cv2.COLOR_GRAY2BGR)


def load_siege_looks(templates_dir: Path) -> SiegeLooks:
    """Raises ``VisionError`` when a picture is missing."""
    arrows = load_template(templates_dir / ARROWS)
    larger = cv2.resize(
        arrows.image, None, fx=SELECTED_SCALE, fy=SELECTED_SCALE, interpolation=cv2.INTER_CUBIC
    )
    title = load_template(templates_dir / TITLE)
    return SiegeLooks(
        (arrows, Template(arrows.name, larger)), Template(title.name, _white(title.image))
    )


def find_arrows(frame: Frame, card: Region, looks: SiegeLooks) -> Point | None:
    """Where the green button of the card at ``card`` is tapped; None without one."""
    area = Region(card.x + ARROWS_AREA.x, card.y + ARROWS_AREA.y, ARROWS_AREA.w, ARROWS_AREA.h)
    for picture in looks.arrows:
        match = match_in_region(frame, picture, area)
        if (
            match.score >= ARROWS_MIN_SCORE
            and _mean_abs_diff(frame, picture, match.location) <= ARROWS_MAX_DIFF
        ):
            return Point(match.location.x + ARROWS_TAP.x, match.location.y + ARROWS_TAP.y)
    return None


def find_choices(
    frame: Frame, icons: Sequence[UnitIcon], looks: SiegeLooks
) -> Mapping[str, Point] | None:
    """Where every known choice of the open window is tapped, by unit; None when the window
    is not open: no title, or a frame that is not dimmed."""
    if is_dimmed(frame) is not True:
        return None
    strip = _white(TITLE_AREA.crop(frame))
    whole = Region(0, 0, TITLE_AREA.w, TITLE_AREA.h)
    title = match_in_region(strip, looks.title, whole)
    if title.score < TITLE_MIN_SCORE:
        return None
    left = max(0, TITLE_AREA.x + title.location.x + CHOICES_AREA.x)
    top = TITLE_AREA.y + title.location.y + CHOICES_AREA.y
    width = min(CHOICES_AREA.w, FRAME_SIZE.width - left)
    area = Region(left, top, width, CHOICES_AREA.h)
    found: dict[str, Point] = {}
    for icon in icons:
        if icon.kind is not SlotKind.SIEGE:
            continue
        match = match_in_region(frame, icon.template, area)
        if (
            match.score >= CHOICE_MIN_SCORE
            and _mean_abs_diff(frame, icon.template, match.location) <= CHOICE_MAX_DIFF
        ):
            found[icon.unit] = Point(
                match.location.x - icon.offset.x + CHOICE_TAP.x,
                match.location.y - icon.offset.y + CHOICE_TAP.y,
            )
    return found
