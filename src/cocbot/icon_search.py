"""Which unit's icon a card of the troop bar shows (``troop_cards``). Pure: no I/O, no input."""

from collections import defaultdict
from collections.abc import Sequence
from functools import partial

import cv2

from cocbot import scaled
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.likeness import MARGIN, rough_scores
from cocbot.troop_bar_layout import TroopBarLayout, UnitIcon
from cocbot.vision import Template, difference, match_in_region

type Place = tuple[UnitIcon, Template, Region]


def may_match(frame: Frame, places: Sequence[Place], limit: float) -> list[Place]:
    """``places`` without those whose template cannot reach the score ``limit`` in its region of
    ``frame``: most cards keep one or two of the 21 icons."""
    groups: defaultdict[tuple[Region, tuple[int, ...]], list[int]] = defaultdict(list)
    left: set[int] = set()
    for number, (_icon, template, region) in enumerate(places):
        if scaled.active() and scaled.is_text(template.image):
            left.add(number)  # searched for in other sizes too
        else:
            groups[region, template.image.shape].append(number)
    least = scaled.worth_a_search(limit) - MARGIN
    for (region, _shape), numbers in groups.items():
        images = [places[number][1].image for number in numbers]
        scores = rough_scores(region.crop(frame), images)
        left.update(n for n, score in zip(numbers, scores, strict=True) if score >= least)
    return [place for number, place in enumerate(places) if number in left]


def _grey_image(image: Frame) -> Frame:
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)


# A grey card matches a little worse: the Grand Warden of another level 0.88, no other
# picture more than 0.44 (25.12.).
GREY_SLACK = 0.05


def unit_of(
    image: Frame, card: Point, layout: TroopBarLayout, *, grey: bool = False, extra: int = 0
) -> tuple[UnitIcon, int] | None:
    """The one icon that is in the card at ``card`` and the x of the card it implies; None
    when no icon matches or more than one does.

    ``grey`` compares the brightness pattern only (a grey card shows the same picture
    without its colours and darker), so the absolute difference is not checked. ``extra``
    widens the search beyond ``icon_slack`` by that many pixels.
    """
    slack = layout.icon_slack + extra
    size = Size(image.shape[1], image.shape[0])
    if grey:
        image = _grey_image(image)
    limit = layout.min_icon_score - (GREY_SLACK if grey else 0)
    places: list[tuple[UnitIcon, Template, Region]] = []
    for icon in layout.icons:
        height, width = icon.template.image.shape[:2]
        region = Region(
            card.x + icon.offset.x - slack,
            card.y + icon.offset.y - slack,
            width + 2 * slack,
            height + 2 * slack,
        )
        try:
            region.require_inside(size)
        except ValueError:
            continue
        template = icon.template
        if grey:
            picture = template.image
            picture = scaled.kept(picture, "grey", partial(_grey_image, picture))
            template = Template(template.name, picture)
        places.append((icon, template, region))
    found: list[tuple[UnitIcon, int]] = []
    for icon, template, region in may_match(image, places, limit):
        match = match_in_region(image, template, region)
        if match.score < limit:
            continue
        if grey or difference(image, template, match) <= layout.max_icon_diff:
            found.append((icon, match.location.x - icon.offset.x))
    return found[0] if len(found) == 1 else None
