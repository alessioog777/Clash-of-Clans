"""The clouds of the search for an opponent at home, and their "Return Home".

The button (a villager on brown, lower left) fades in some seconds after the search began and
leads back to the village; the search ends, nothing is lost but its fee. It has the place and
nearly the look of the one on the page "attacked", so the clouds are asked for as well.
Where it stands the enemy village has the troop bar: a tap that comes too late selects a card
at most, it puts nothing down.

There are two crops: the game draws its letters a little differently at 16:10 (27.12., the
clouds of a recording) and at 16:9 (the crop of the page "attacked", the very same there).
Only the farm's search uses this (``scout_home``): in a ranked battle or a war leaving the
clouds may cost an attack.
"""

from functools import cache

from cocbot.geometry import Frame, Point, Region
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

TEMPLATES = ("dialog/clouds_home_en.png", "dialog/attacked_home_wide_en.png")
REGION = Region(21, 621, 114, 114)
MIN_SCORE = 0.87
# Lit 0 to 4 in the live pictures, 9 to 14 at 95 to 93 % on the way in or out, 37 and more
# half faded in.
MAX_DIFF = 9.0


@cache
def _templates() -> tuple[Template, ...]:
    return tuple(load_template(TEMPLATES_DIR / name) for name in TEMPLATES)


def home_button(frame: Frame) -> Point | None:
    """The middle of "Return Home" while it is there and fully lit. Whether the frame shows
    the clouds is the classifier's to say."""
    for template in _templates():
        match = match_in_region(frame, template, REGION)
        if match.score >= MIN_SCORE and difference(frame, template, match) <= MAX_DIFF:
            height, width = template.image.shape[:2]
            return Point(match.location.x + width // 2, match.location.y + height // 2)
    return None
