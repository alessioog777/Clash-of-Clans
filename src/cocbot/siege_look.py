"""The siege card of a filled clan castle, and the small window that changes it. Pure.

With troops in the clan castle the siege card starts as the clan castle's banner and shows
a green button with two arrows at its lower right. That button opens the window "Change
Troops" above the card: one card per choice (the banner, the siege machines of the army),
lit, over a frame that is dimmed. Seen on 2026-12-24 with the Stone Slammer as the only
siege machine, and on 2026-12-30 with five: a donated Battle Blimp and Flame Flinger (the
badge of the clan at their upper left) and three of the army, the chosen one among them.
There no banner is offered. When a donated machine that was chosen last is gone, the game puts
the first one of the army on the card (seen on 2026-12-31: the Flame Flinger). Everything here
is found by its picture, or it is not there.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.dimming import FRAME_SIZE, is_dimmed
from cocbot.geometry import Frame, Point, Region
from cocbot.troop_bar import TroopBar
from cocbot.troop_bar_layout import SlotKind, UnitIcon
from cocbot.vision import MatchResult, Template, difference, load_template, match_in_region

BANNER = "clan_banner"
SLAMMER = "stone_slammer"
BLIMP = "battle_blimp"
FLINGER = "flame_flinger"
BARRACKS = "siege_barracks"
# What the bot finds in the window.
CHOICES = (SLAMMER, BLIMP, FLINGER, BARRACKS, BANNER)
# No choice, but a place beside the window: a tap there closes it and changes nothing.
OUTSIDE = "outside"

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
# The title of the window. The map shines through around its letters, so only what is lighter
# than anything else of a dimmed frame is compared. In steps and a little blurred: the window
# opens a part of a pixel higher or lower, and the edges of the letters change with it (seen
# live on 31.12.: 0.79 in plain black and white, so that a battle was lost).
TITLE = "siege/change_troops.png"
TITLE_AREA = Region(100, 455, 1000, 45)
TITLE_DARK = 150
TITLE_MIN_SCORE = 0.75
# Where the cards of the choices lie, relative to the title: at most six side by side.
CHOICES_AREA = Region(-10, 25, 520, 115)
# The picture of a siege machine is that of its card in the bar, a little lighter here
# (difference 14.7 to 17.1 measured, any other machine 36 and more; a dimmed copy of it has
# far more).
CHOICE_MIN_SCORE = 0.90
CHOICE_MAX_DIFF = 25.0
# Where a choice is tapped, relative to its card (77 pixels wide).
CHOICE_TAP = Point(38, 38)


@dataclass(frozen=True)
class SiegeLooks:
    # The green button, on an untouched and on a selected card.
    arrows: tuple[Template, Template]
    # Its light parts alone (``_light``).
    title: Template


def _light(image: Frame) -> Frame:
    over = np.clip(image.min(axis=2).astype(np.float32) - TITLE_DARK, 0, None)
    light = (over * (255 / (255 - TITLE_DARK))).astype(np.uint8)
    return cv2.cvtColor(cv2.GaussianBlur(light, (5, 5), 0), cv2.COLOR_GRAY2BGR)


def load_siege_looks(templates_dir: Path) -> SiegeLooks:
    """Raises ``VisionError`` when a picture is missing."""
    arrows = load_template(templates_dir / ARROWS)
    larger = cv2.resize(
        arrows.image, None, fx=SELECTED_SCALE, fy=SELECTED_SCALE, interpolation=cv2.INTER_CUBIC
    )
    title = load_template(templates_dir / TITLE)
    return SiegeLooks(
        (arrows, Template(arrows.name, larger)), Template(title.name, _light(title.image))
    )


def find_arrows(frame: Frame, card: Region, looks: SiegeLooks) -> Point | None:
    """Where the green button of the card at ``card`` is tapped; None without one."""
    area = Region(card.x + ARROWS_AREA.x, card.y + ARROWS_AREA.y, ARROWS_AREA.w, ARROWS_AREA.h)
    for picture in looks.arrows:
        match = match_in_region(frame, picture, area)
        if match.score >= ARROWS_MIN_SCORE and difference(frame, picture, match) <= ARROWS_MAX_DIFF:
            return Point(match.location.x + ARROWS_TAP.x, match.location.y + ARROWS_TAP.y)
    return None


def siege_card(bar: TroopBar | None) -> str | None:
    """What the one siege card of ``bar`` shows, of ``CHOICES``; None for anything else."""
    found = [slot.unit for slot in bar.slots if slot.kind is SlotKind.SIEGE] if bar else []
    return found[0] if len(found) == 1 and found[0] in CHOICES else None


def _first(frame: Frame, icon: UnitIcon, area: Region) -> MatchResult | None:
    """The leftmost place of ``icon`` in ``area``: a machine that was donated and that the army
    has too is there twice, the donated one first."""
    found = None
    while area.w >= icon.template.image.shape[1]:
        match = match_in_region(frame, icon.template, area)
        if (
            match.score < CHOICE_MIN_SCORE
            or difference(frame, icon.template, match) > CHOICE_MAX_DIFF
        ):
            break
        found = match
        # What is left of that card.
        area = Region(area.x, area.y, match.location.x - icon.offset.x - area.x, area.h)
    return found


def find_choices(
    frame: Frame, icons: Sequence[UnitIcon], looks: SiegeLooks
) -> Mapping[str, Point] | None:
    """Where every known choice of the open window is tapped, by unit; None when the window
    is not open: no title, or a frame that is not dimmed."""
    if is_dimmed(frame) is not True:
        return None
    strip = _light(TITLE_AREA.crop(frame))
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
        match = _first(frame, icon, area)
        if match is not None:
            found[icon.unit] = Point(
                match.location.x - icon.offset.x + CHOICE_TAP.x,
                match.location.y - icon.offset.y + CHOICE_TAP.y,
            )
    return found
