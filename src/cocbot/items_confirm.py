"""The confirm dialog some items show after "Use", and the backpack after it. Pure.

Captured for two items (21.12.): the Builder Potion's "Speed Up Builders?" and the Power
Potion's "Boost Troops and Spells?", each with a red X and one blue button showing the
item count and the item's own icon. Each item has its own title template
(``CONFIRM_TITLES``) and button icon; for any other item ``confirm_button`` answers None
and the flow closes the dialog by its X.

The button is accepted only when everything fits: the dialog shows exactly the item's own
title (another item's title is refused), the body left of the icon is blue (a gem button
is green), no gem shows anywhere on the button, and the item's own button icon is found
right of the count. Anything else is unclear: no answer.
"""

from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.items_layout import (
    CONFIRM_BODY,
    CONFIRM_BUTTON,
    CONFIRM_ICON_SEARCH,
    CONFIRM_POINT,
    CONFIRM_TITLE_SEARCH,
    CONFIRM_TITLES,
    CONFIRM_X,
    COUNT_BELOW,
    TEMPLATE_DIR,
    TIMER_BELOW,
)
from cocbot.items_vision import MIN_SCORE, _require, found, score_at
from cocbot.vision import TEMPLATES_DIR, Template, load_template, match_in_region

# The blue body: hue 95..115 (OpenCV, 0..180), saturated and bright; the captured button
# is 96 % blue and 0 % green. The count ("1") and the edge take the rest.
BLUE_HUE = (95, 115)
GREEN_HUE = (35, 85)
MIN_BLUE = 0.80
MAX_GREEN = 0.02
# A gem (the HUD gem or the button-sized one) scoring this anywhere on the button: refused.
GEM_SCORE = 0.70
GEM_MAX_DIFF = 40.0
GEMS = ("village/gem.png", "upgrade/gem_button.png")
# The running potion's timer under its slot: light green text ("59m 56s", 19 % of the band
# on the capture, 0 % without a timer).
TIMER_HUE = (25, 50)
MIN_TIMER = 0.08
# The count under the slot changed (4/5 -> 3/5: mean difference 43; unchanged slots < 2).
COUNT_CHANGED = 8.0


@cache
def _gem(name: str) -> Template:
    return load_template(TEMPLATES_DIR / name)


def _icon_path(item: str):
    return TEMPLATES_DIR / TEMPLATE_DIR / f"confirm_icon_{item}.png"


def _fraction(frame: Frame, region: Region, hue: tuple[int, int], sat: int, val: int) -> float:
    hsv = cv2.cvtColor(np.ascontiguousarray(region.crop(frame)), cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[..., 0] >= hue[0])
        & (hsv[..., 0] <= hue[1])
        & (hsv[..., 1] >= sat)
        & (hsv[..., 2] >= val)
    )
    return float(mask.mean())


def confirm_titles(frame: Frame) -> list[str]:
    """The items whose confirm title the frame shows under a red X (none without the X)."""
    _require(frame)
    if found(frame, "confirm_x", CONFIRM_X) is None:
        return []
    return [
        item
        for item, title in CONFIRM_TITLES.items()
        if found(frame, title, CONFIRM_TITLE_SEARCH) is not None
    ]


def confirm_shown(frame: Frame) -> bool:
    """A confirm dialog: its red X and a known confirm title ("Speed Up", "Boost Troops")."""
    return bool(confirm_titles(frame))


def gem_on_button(frame: Frame) -> float:
    """The best gem score on the confirm button (0 when no gem is there)."""
    best = 0.0
    for name in GEMS:
        tpl = _gem(name)
        match = match_in_region(frame, tpl, CONFIRM_BUTTON)
        h, w = tpl.image.shape[:2]
        at = match.location
        patch = frame[at.y : at.y + h, at.x : at.x + w]
        if float(cv2.absdiff(patch, tpl.image).mean()) <= GEM_MAX_DIFF:
            best = max(best, match.score)
    return best


def confirm_button(frame: Frame, item: str) -> Point | None:
    """Where to tap the blue confirm button of ``item``; None unless it is clearly the
    item's own button (its own title only, blue, no gem, the item's icon) on a confirm
    dialog."""
    _require(frame)
    if confirm_titles(frame) != [item] or not _icon_path(item).exists():
        return None
    if _fraction(frame, CONFIRM_BODY, BLUE_HUE, 100, 100) < MIN_BLUE:
        return None
    if _fraction(frame, CONFIRM_BUTTON, GREEN_HUE, 80, 80) > MAX_GREEN:
        return None
    if gem_on_button(frame) >= GEM_SCORE:
        return None
    if score_at(frame, f"confirm_icon_{item}", CONFIRM_ICON_SEARCH)[0] < MIN_SCORE:
        return None
    return CONFIRM_POINT


def _below(slot: Point, offsets: tuple[int, int, int, int]) -> Region:
    dx, dy, w, h = offsets
    return Region(slot.x + dx, slot.y + dy, w, h)


def _timer(frame: Frame, slot: Point) -> bool:
    return _fraction(frame, _below(slot, TIMER_BELOW), TIMER_HUE, 100, 150) >= MIN_TIMER


def use_seen(before: Frame, after: Frame, slot: Point) -> bool:
    """The backpack after the confirm shows the item used: a green timer under its slot
    that ``before`` (the backpack when it was opened) did not show, or its count changed
    from ``before``."""
    _require(before)
    _require(after)
    if _timer(after, slot) and not _timer(before, slot):
        return True
    count = _below(slot, COUNT_BELOW)
    diff = cv2.absdiff(count.crop(before), count.crop(after))
    return float(diff.mean()) >= COUNT_CHANGED
