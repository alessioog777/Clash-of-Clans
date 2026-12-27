"""What the free rewards look like. Pure: no I/O besides templates, no input.

Words over scenery (the green "Claim!", the names of the cart's bar) are compared as masks
of their letters, so the picture behind them does not count; labels on a plain button and
the red X are compared as they are. Every reader works on the normal picture and on one
0.88 times as bright (the game dims itself when nobody touches it), and says "not there"
under a window (0.6 times as bright). Unsure is always "not there".
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.rewards_layout import (
    CARD_BODY,
    CART_COLLECT,
    CART_COLLECT_TAP,
    CART_HALF,
    CART_LABEL_HALF,
    CART_LABEL_OFF,
    CART_PAN,
    CART_REFERENCE,
    CART_TITLE,
    CART_VIEW,
    CONTINUE,
    FRAME,
    HAMMERS,
    PASS_BADGE,
    PASS_CARDS,
    PASS_CLAIM,
    PASS_CLAIM_MORE,
    PASS_MORE_OFF,
    PASS_SHIELD,
    PASS_TAB,
    PASS_X,
    PROFILE_CLAIMS,
    PROFILE_LIST,
    PROFILE_TAB,
    PROFILE_TAB_BADGE,
    PROFILE_X,
    TEMPLATE_DIR,
)
from cocbot.upgrade_view import ViewFit
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

MIN_SCORE = 0.85
# Mean difference to the template: 0.88 of its brightness is about 25, 0.6 is over 60.
MAX_DIFF = 40.0
MASK_SCORE = 0.80
CART_SCORE = 0.70
HAMMER_SCORE = 0.90
# The badge: a red square of about 20x20 with white digits in it.
BADGE_SIDE = (15, 26)
BADGE_MIN_RED = 130
BADGE_MIN_WHITE = 12
MIN_CARD_GREEN = 0.6
# Two looks at a list or a track are the same view below this mean difference (measured:
# 0..1 at rest, 8..10 when a card was claimed, 32..44 after a swipe).
SAME_VIEW = 15.0


def _require(frame: Frame) -> None:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape != (FRAME.height, FRAME.width, 3)
    ):
        raise VisionError(f"the rewards readers need a uint8 BGR frame of {FRAME}")


def _channels(image: Frame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pixels = image.astype(np.int16)
    return pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]


def claim_green(image: Frame) -> np.ndarray:
    """The letters of "Claim!" (BGR 51, 255, 102), not the green of the card (37, 176, 33)."""
    blue, green, red = _channels(image)
    return (green >= 200) & (red >= 70) & (red <= 135) & (blue <= 80)


def cream(image: Frame) -> np.ndarray:
    """The letters of the name over a selected building."""
    blue, green, red = _channels(image)
    return (red >= 205) & (green >= 200) & (blue >= 110) & (blue <= 215) & (red - blue >= 25)


def white(image: Frame) -> np.ndarray:
    return image.min(axis=2) >= 190


@cache
def template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png")


def _found(frame: Frame, name: str, region: Region, min_score: float = MIN_SCORE) -> Point | None:
    """The middle of ``name`` in ``region`` when it is clearly there."""
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    if match.score < min_score:
        return None
    height, width = tpl.image.shape[:2]
    at = match.location
    if difference(frame, tpl, match) > MAX_DIFF:
        return None
    return Point(at.x + width // 2, at.y + height // 2)


def _words(
    frame: Frame,
    name: str,
    region: Region,
    letters: Callable[[Frame], np.ndarray],
    min_score: float = MASK_SCORE,
) -> list[Point]:
    """Top-left corners of the word ``name`` in ``region``, left to right."""
    wanted = letters(template(name).image).astype(np.float32)
    mask = letters(region.crop(frame)).astype(np.float32)
    if not mask.any():
        return []
    usual, wanted = wanted, scaled.fitted(mask, wanted)
    height, width = wanted.shape
    dx, dy = scaled.offset(wanted, usual)
    result = cv2.matchTemplate(mask, wanted, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    found: list[Point] = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < min_score:
            return sorted(found, key=lambda point: point.x)
        found.append(Point(region.x + x + dx, region.y + y + dy))
        result[max(y - height, 0) : y + height, max(x - width, 0) : x + width] = -1.0


# --- the village -------------------------------------------------------------------------
def badge(frame: Frame, region: Region) -> bool:
    """A red badge with a white number in ``region`` (a button's corner)."""
    _require(frame)
    crop = region.crop(frame)
    blue, green, red = _channels(crop)
    fill = ((red >= 165) & (green <= 80) & (blue <= 105)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(fill)
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if not (BADGE_SIDE[0] <= w <= BADGE_SIDE[1] and BADGE_SIDE[0] <= h <= BADGE_SIDE[1]):
            continue
        digits = int(np.count_nonzero(white(crop[y : y + h, x : x + w])))
        if area >= BADGE_MIN_RED and digits >= BADGE_MIN_WHITE:
            return True
    return False


def pass_waits(frame: Frame) -> bool:
    """The button of the pass (its shield) with a red badge. Without the shield another
    button of the event bar, with a badge of its own, may stand there."""
    return badge(frame, PASS_BADGE) and _found(frame, "pass_button", PASS_SHIELD) is not None


def cart_place(fit: ViewFit) -> Point:
    """Where the loot cart stands in the view ``fit``."""
    scale, dx, dy = CART_VIEW
    taken = ViewFit(True, scale=scale, dx=dx, dy=dy)
    origin = taken.map(Point(0, 0))
    reference = Point(
        round((CART_REFERENCE.x - origin.x) / scale), round((CART_REFERENCE.y - origin.y) / scale)
    )
    return fit.map(reference)


def _around(at: Point, half: tuple[int, int], pan: int) -> Region:
    left, top = max(at.x - half[0] - pan, 0), max(at.y - half[1] - pan, 0)
    return Region(left, top, 2 * (half[0] + pan), 2 * (half[1] + pan))


def _found_any(frame: Frame, names: tuple[str, ...], region: Region) -> Point | None:
    """The cart is small and drawn between pixels: two real crops of each part, either."""
    hits = (_found(frame, name, region, CART_SCORE) for name in names)
    return next((hit for hit in hits if hit is not None), None)


def find_cart(frame: Frame, place: Point) -> Point | None:
    """The middle of the loot cart near ``place`` with its label "Collect" right above."""
    _require(frame)
    cart = _found_any(frame, ("cart", "cart_b"), _around(place, CART_HALF, CART_PAN))
    if cart is None:
        return None
    above = Point(cart.x + CART_LABEL_OFF.x, cart.y + CART_LABEL_OFF.y)
    labels = ("cart_label", "cart_label_b")
    return cart if _found_any(frame, labels, _around(above, CART_LABEL_HALF, 5)) else None


def cart_button(frame: Frame) -> Point | None:
    """Where to tap "Collect" in the bar of the selected loot cart; None for any other bar."""
    _require(frame)
    if len(_words(frame, "cart_title", CART_TITLE, cream)) != 1:
        return None
    labels = _words(frame, "cart_collect", CART_COLLECT, white)
    if len(labels) != 1:
        return None
    height, width = template("cart_collect").image.shape[:2]
    return Point(
        labels[0].x + width // 2 + CART_COLLECT_TAP.x,
        labels[0].y + height // 2 + CART_COLLECT_TAP.y,
    )


# --- the pass ----------------------------------------------------------------------------
def pass_x_shown(frame: Frame) -> bool:
    _require(frame)
    return _found(frame, "close_x", PASS_X) is not None


def pass_shown(frame: Frame) -> bool:
    """The full screen of the season or event pass: its X and the tab "Pass Rewards". The
    name of the season is not looked at."""
    return pass_x_shown(frame) and (len(_words(frame, "pass_rewards", PASS_TAB, white)) == 1)


def pass_claims(frame: Frame) -> list[Point]:
    """The middle of every whole "Claim!" on a green card of the lower row, each card once."""
    _require(frame)
    height, width = template("claim_word").image.shape[:2]
    found = []
    words = _words(frame, "claim_word", PASS_CLAIM, claim_green)
    if scaled.wide():
        words += [
            more
            for more in _words(frame, "claim_word", PASS_CLAIM_MORE, claim_green)
            if not any(abs(more.x - at.x - PASS_MORE_OFF.x) < width for at in words)
        ]
    for at in words:
        body = Region(at.x + CARD_BODY.x, at.y + CARD_BODY.y, CARD_BODY.w, CARD_BODY.h)
        blue, green, red = _channels(body.crop(frame))
        card = (green >= 110) & (green - red >= 70) & (green - blue >= 70)
        if float(np.count_nonzero(card)) >= MIN_CARD_GREEN * card.size:
            found.append(Point(at.x + width // 2, at.y + height // 2))
    return found


def chest_shown(frame: Frame) -> int:
    """How many hammers are left under a chest (0: no chest that waits for a tap)."""
    _require(frame)
    tpl = template("hammer").image
    result = cv2.matchTemplate(HAMMERS.crop(frame), tpl, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    height, width = tpl.shape[:2]
    count = 0
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < HAMMER_SCORE:
            return count
        patch = frame[HAMMERS.y + y :, HAMMERS.x + x :][:height, :width]
        if scaled.difference(patch, tpl) <= MAX_DIFF:
            count += 1
        result[max(y - 20, 0) : y + 20, max(x - 20, 0) : x + 20] = -1.0


def continue_shown(frame: Frame) -> bool:
    """The green "Continue" under what a chest held."""
    _require(frame)
    return _found(frame, "continue_label", CONTINUE) is not None


# --- the profile -------------------------------------------------------------------------
def profile_x_shown(frame: Frame) -> bool:
    _require(frame)
    return _found(frame, "profile_x", PROFILE_X) is not None


def profile_shown(frame: Frame) -> bool:
    """The profile window with its tab "My Profile" in front."""
    return profile_x_shown(frame) and _found(frame, "my_profile", PROFILE_TAB) is not None


def tab_badge(frame: Frame) -> np.ndarray | None:
    """The badge of the tab "My Profile" (how many achievements wait); None without one."""
    if not badge(frame, PROFILE_TAB_BADGE):
        return None
    return PROFILE_TAB_BADGE.crop(frame).copy()


def achievement_claims(frame: Frame) -> list[Point]:
    """The middle of every whole "Claim Reward" button, top to bottom."""
    _require(frame)
    area = PROFILE_CLAIMS.crop(frame)
    tpl = scaled.fitted(area, template("claim_reward").image)
    height, width = tpl.shape[:2]
    result = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    found = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < MIN_SCORE:
            return sorted(found, key=lambda point: point.y)
        left, top = PROFILE_CLAIMS.x + x, PROFILE_CLAIMS.y + y
        patch = frame[top : top + height, left : left + width]
        if scaled.difference(patch, tpl) <= MAX_DIFF:
            found.append(Point(left + width // 2, top + height // 2))
        result[max(y - height, 0) : y + height, :] = -1.0


# --- scrolling ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Strip:
    """The part of a frame that scrolls, small and grey."""

    pixels: np.ndarray

    def same(self, other: "Strip") -> bool:
        return float(np.abs(self.pixels - other.pixels).mean()) < SAME_VIEW


def _strip(frame: Frame, region: Region) -> Strip:
    grey = cv2.cvtColor(np.ascontiguousarray(region.crop(frame)), cv2.COLOR_BGR2GRAY)
    size = (region.w // 4, region.h // 4)
    return Strip(cv2.resize(grey, size, interpolation=cv2.INTER_AREA).astype(np.float32))


def track_strip(frame: Frame) -> Strip:
    _require(frame)
    return _strip(frame, PASS_CARDS)


def list_strip(frame: Frame) -> Strip:
    _require(frame)
    return _strip(frame, PROFILE_LIST)
