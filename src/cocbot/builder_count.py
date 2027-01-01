"""The builder counter "F/T" of the home village, without the goblin that an event lends.

Live 1.1.2027: a goblin's face stood over "1/7" while all six builders were at work. Nobody
has seen yet what the goblin asks for, and the one in the laboratory takes gems: so it is
never a free builder. With the goblin's face one builder is taken off both numbers; seven
without the face (the goblin at work?) stay unread, and then nothing is bought.
"""

from cocbot.geometry import Frame, Region
from cocbot.glyphs import MAX_BUILDERS, read_fraction
from cocbot.upgrade_layout import BUILDER_STRIP
from cocbot.upgrade_menu_layout import BUILDERS_TAB, BUILDERS_TAB_SCALE
from cocbot.upgrade_menu_points import FACE_AREA, GOBLIN_TEMPLATE
from cocbot.upgrade_vision import template
from cocbot.vision import difference, match_in_region

TAB_GOBLIN_TEMPLATE, TAB_GOBLIN_AREA = "menu/goblin_tab.png", Region(830, 666, 48, 40)
MIN_SCORE, MAX_DIFF = 0.85, 25.0


def _goblin(frame: Frame, name: str, area: Region) -> bool:
    match = match_in_region(frame, template(name), area)
    return match.score >= MIN_SCORE and difference(frame, template(name), match) <= MAX_DIFF


def _own(read: tuple[int, int] | None) -> tuple[int, int] | None:
    """``read`` without the goblin, who is free whenever the face is his."""
    return None if read is None or read[0] < 1 else (read[0] - 1, read[1] - 1)


def read_builder_strip(frame: Frame) -> tuple[int, int] | None:
    """The player's own builders "F/T" above "Build"; None when unsure."""
    if _goblin(frame, GOBLIN_TEMPLATE, FACE_AREA):
        return _own(read_fraction(frame, BUILDER_STRIP, most=MAX_BUILDERS + 1))
    return read_fraction(frame, BUILDER_STRIP)


def read_builders_tab(frame: Frame) -> tuple[int, int] | None:
    """The same on the builders tab of the open menu."""
    if _goblin(frame, TAB_GOBLIN_TEMPLATE, TAB_GOBLIN_AREA):
        most = MAX_BUILDERS + 1
        return _own(read_fraction(frame, BUILDERS_TAB, scale=BUILDERS_TAB_SCALE, most=most))
    return read_fraction(frame, BUILDERS_TAB, scale=BUILDERS_TAB_SCALE)
