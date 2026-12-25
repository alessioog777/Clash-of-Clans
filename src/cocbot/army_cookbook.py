"""Reading the army editor: which tab is open and the recipe cards of the Cookbook tab.

A card is found by its green "Use" button (template ``army/use.png``, in the button column
of the list). Its title bar lies 35 pixels above the button; the title is matched against
one template per known recipe (``army/title_<id>.png``). A title counts only when the
whole template matches, its last glyph (the number of the recipe) matches on its own and
no further glyph follows it: "TH12 - Fire in the Sky 3" is not taken for "... 2" or
"... 30". Anything else is the recipe "unknown". A card counts only when its button and
its title lie fully inside the visible part of the list.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.army_layout import LIST_VIEW, inside
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.vision import Template, difference, load_template, match_in_region

UNKNOWN = "unknown"
TEMPLATE_DIR = "army"
USE_TEMPLATE = "use.png"
TITLE_PREFIX = "title_"
# Search column of the "Use" template (its match lies at x = 1028 on every frame seen).
USE_COLUMN = Region(990, LIST_VIEW.y, 135, LIST_VIEW.h)
USE_MIN_SCORE = 0.85
USE_MAX_DIFF = 16.0
# The button around the matched template, relative to the match.
USE_OFFSET = Point(-26, -3)
USE_SIZE = (108, 34)
# The title search area relative to the matched "Use" template.
TITLE_OFFSET = Point(112 - 1028, -44)
TITLE_SIZE = (460, 36)
TITLE_MIN_SCORE = 0.9
TITLE_MAX_DIFF = 20.0
TAIL_W = 16
TAIL_MIN_SCORE = 0.8
# Right after the end of a title template: the plain title bar, no glyph (its white face
# or its dark outline): at most END_MAX_ODD pixels further than END_ODD from the median.
END_W = 4
END_MAX_ODD = 2
END_ODD = 60
# Two recipe templates closer than this on one card: "unknown".
TITLE_MARGIN = 0.02
# The card around the matched "Use" template.
CARD_TOP = -42
CARD_H = 186
# Tab backgrounds: the open tab is lighter. Strips without text and the mean [b, g, r]
# colour of such a strip, open and shut.
TAB_STRIPS: Mapping[str, Region] = {
    "my_army": Region(130, 118, 80, 10),
    "saved": Region(470, 118, 50, 10),
    "cookbook": Region(775, 118, 70, 10),
}
TAB_OPEN = (53, 77, 122)
TAB_SHUT = (45, 57, 85)
TAB_TOLERANCE = 12


@dataclass(frozen=True)
class Card:
    recipe: str
    # The green "Use" button and the whole card around it.
    use: Region
    card: Region

    @property
    def use_point(self) -> Point:
        return self.use.center()


@dataclass(frozen=True)
class CookbookVision:
    use: Template
    titles: Mapping[str, Template]

    @property
    def recipes(self) -> tuple[str, ...]:
        return tuple(self.titles)


def load_cookbook_vision(templates_dir: Path) -> CookbookVision:
    """The "Use" template and every title template of ``<templates_dir>/army``."""
    directory = templates_dir / TEMPLATE_DIR
    use = load_template(directory / USE_TEMPLATE)
    titles = {
        path.stem[len(TITLE_PREFIX) :]: load_template(path)
        for path in sorted(directory.glob(f"{TITLE_PREFIX}*.png"))
    }
    if not titles:
        raise VisionError(f"no recipe title templates ({TITLE_PREFIX}*.png) in {directory}")
    for recipe, template in titles.items():
        if recipe == UNKNOWN or template.image.shape[1] <= TAIL_W:
            raise VisionError(f"recipe title template {recipe!r} cannot be used")
    return CookbookVision(use, titles)


def read_tab(frame: Frame) -> str | None:
    """The open tab ("my_army", "saved", "cookbook"); None unless exactly one is open and
    the others are plainly shut."""
    open_tabs, shut = [], 0
    for name, strip in TAB_STRIPS.items():
        mean = strip.crop(frame).reshape(-1, 3).mean(axis=0)
        if _near(mean, TAB_OPEN):
            open_tabs.append(name)
        elif _near(mean, TAB_SHUT):
            shut += 1
    if len(open_tabs) != 1 or shut != len(TAB_STRIPS) - 1:
        return None
    return open_tabs[0]


def _near(mean: np.ndarray, color: tuple[int, int, int]) -> bool:
    return bool(np.all(np.abs(mean - np.array(color)) <= TAB_TOLERANCE))


def _peaks(frame: Frame, template: Template, region: Region) -> list[tuple[float, Point]]:
    """Every match of ``template`` in ``region`` (20 pixels apart), each with its mean
    difference and its top-left corner; the best match first."""
    crop = np.ascontiguousarray(region.crop(frame))
    image = scaled.fitted(crop, template.image)
    dx, dy = scaled.offset(image, template.image)
    height, width = image.shape[:2]
    scores = cv2.matchTemplate(crop, image, cv2.TM_CCOEFF_NORMED)
    scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
    found: list[tuple[float, Point]] = []
    while True:
        _, best, _, (x, y) = cv2.minMaxLoc(scores)
        if best < USE_MIN_SCORE:
            return found
        diff = scaled.difference(crop[y : y + height, x : x + width], image)
        found.append((diff, Point(region.x + x + dx, region.y + y + dy)))
        scores[max(0, y - 20) : y + 20, max(0, x - 20) : x + 20] = -1.0


def _title_score(frame: Frame, template: Template, region: Region) -> float | None:
    """The score of one title template in ``region``; None when a check fails."""
    match = match_in_region(frame, template, region)
    if match.score < TITLE_MIN_SCORE or difference(frame, template, match) > TITLE_MAX_DIFF:
        return None
    # What matched, and where it starts: in a scaled picture not the template's own size.
    image = template.image if match.image is None else match.image
    height, width = image.shape[:2]
    dx, dy = scaled.offset(image, template.image)
    at = Point(match.location.x - dx, match.location.y - dy)
    tail = Template(template.name, np.ascontiguousarray(image[:, width - TAIL_W :]))
    near = Region(at.x + width - TAIL_W - 2, at.y - 2, TAIL_W + 4, height + 4)
    if not inside(near, Region(0, 0, frame.shape[1], frame.shape[0])):
        return None
    if match_in_region(frame, tail, near).score < TAIL_MIN_SCORE:
        return None
    end = Region(at.x + width, at.y, END_W, height)
    if end.x + end.w > frame.shape[1]:
        return None
    strip = end.crop(frame).reshape(-1, 3).astype(np.int16)
    odd = np.abs(strip - np.median(strip, axis=0)).max(axis=1) > END_ODD
    if int(np.count_nonzero(odd)) > END_MAX_ODD:
        return None
    return match.score


def read_title(frame: Frame, vision: CookbookVision, region: Region) -> str:
    """The recipe whose title is in ``region``, or "unknown"."""
    scores = []
    for recipe, template in vision.titles.items():
        score = _title_score(frame, template, region)
        if score is not None:
            scores.append((score, recipe))
    if not scores:
        return UNKNOWN
    scores.sort(reverse=True)
    if len(scores) > 1 and scores[0][0] - scores[1][0] < TITLE_MARGIN:
        return UNKNOWN
    return scores[0][1]


def read_cards(frame: Frame, vision: CookbookVision) -> tuple[Card, ...]:
    """The recipe cards whose "Use" button lies fully in the list, top to bottom."""
    cards: list[Card] = []
    for diff, at in _peaks(frame, vision.use, USE_COLUMN):
        if diff > USE_MAX_DIFF:
            continue
        use = Region(at.x + USE_OFFSET.x, at.y + USE_OFFSET.y, *USE_SIZE)
        if not inside(use, LIST_VIEW):
            continue
        title = Region(at.x + TITLE_OFFSET.x, at.y + TITLE_OFFSET.y, *TITLE_SIZE)
        recipe = read_title(frame, vision, title) if inside(title, LIST_VIEW) else UNKNOWN
        card = Region(LIST_VIEW.x, at.y + CARD_TOP, LIST_VIEW.w, CARD_H)
        cards.append(Card(recipe, use, card))
    return tuple(sorted(cards, key=lambda card: card.use.y))


def same_cards(first: tuple[Card, ...], second: tuple[Card, ...], slack: int = 2) -> bool:
    """Whether two looks show the same recipes at the same places (within ``slack``)."""
    if len(first) != len(second):
        return False
    return all(
        a.recipe == b.recipe and abs(a.use.x - b.use.x) <= slack and abs(a.use.y - b.use.y) <= slack
        for a, b in zip(first, second, strict=True)
    )


def list_moved(before: Frame, after: Frame, max_diff: float = 1.0) -> bool:
    """Whether the visible part of the list differs between two frames."""
    a = LIST_VIEW.crop(before).astype(np.int16)
    b = LIST_VIEW.crop(after).astype(np.int16)
    return float(np.abs(a - b).mean()) > max_diff
