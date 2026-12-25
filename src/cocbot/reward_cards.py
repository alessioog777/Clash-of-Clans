"""The cards of the "Pick a Reward!" popup: what they are, and which one to choose.

The popup (screen "reward_popup") shows three cards over the dimmed battle; when nobody
taps, it closes after about ten seconds and the game keeps the card it framed in white
(captures/en/atk2: the frost yeti card of b_00110 was in the troop bar from b_00116 on).
Seen on real frames (captures/en/atk2, dragon2, result, result2), always in the same
places of a 1200x750 frame: an event currency card on the left ("Rock", smaller), a
resource card in the middle ("Gold" or "Elixir", 124 921 to 298 815), a troop card on
the right ("Frost Yeti", "Ice Minion", "Bag of Frostmites"). A resource whose storage
is full has a red "Full!" tag on its card. No card shows a gem price and no popup had a
confirm button.

A card is recognised by its title (``reward/<name>.png``, a crop of the white title with
its outline: 1.00 on every frame that shows it, below 0.6 on every other card) inside
``TITLE_AREA``; gold and elixir in addition by the colour of their icon above the title
(a yellow coin, a pink drop: 0.90 and more of the icon, every other card 0.03 at most),
so that the "Elixir" of a "Dark Elixir" card is not taken for elixir. Two titles on one
card make it unrecognised. A card without a picture here (dark elixir, other troops) is
never chosen. The cards of the popup after a battle are drawn larger: their titles do
not match and nothing is chosen there.

The choice: the first entry of the order of the mode (``farm_order`` or ``war_order`` of
``config/reward.toml``) that names a recognised card (by name, or by its kind "resource",
"troop", "event") without "Full!"; none when no entry does.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.errors import AttackError, VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.images import read_image
from cocbot.vision import read_layout_toml

# The cards known by name, and their kind.
CARDS: Mapping[str, str] = {
    "gold": "resource",
    "elixir": "resource",
    "dark_elixir": "resource",
    "rock": "event",
    "frost_yeti": "troop",
    "ice_minion": "troop",
    # Kind not verified: it may be a spell of the event.
    "bag_of_frostmites": "troop",
}
KINDS = frozenset(CARDS.values())
MODES = ("farm", "war")
TEMPLATE = "reward/{name}.png"
FULL_TEMPLATE = "reward/full.png"
SIZE = Size(1200, 750)
# Where the titles of the cards of the popup during a battle are searched (centres seen:
# y 453 to 470), and where a card may be tapped at all.
TITLE_AREA = Region(200, 400, 800, 120)
CARD_AREA = Region(240, 230, 745, 330)
# A title, and the "Full!" tag, match with at least this correlation and at most this
# mean absolute difference per channel (a card still flying in: 16).
MIN_SCORE = 0.9
MAX_DIFF = 12.0
# The icon of a card: its centre lies this far above the centre of the title. The card
# is tapped there.
ICON_DY = -113
ICON_HALF = 25
# Gold and elixir: share of the icon pixels (saturation and value above 120) of their hue.
ICON_HUES: Mapping[str, tuple[int, int]] = {"gold": (15, 35), "elixir": (135, 165)}
MIN_ICON_SHARE = 0.5
# Where "Full!" is searched, relative to the centre of the title (seen: dx -67, dy -216).
FULL_BOX = (-130, -250, 120, 70)
# Titles closer than this in x are on one card.
SAME_CARD_DX = 60


@dataclass(frozen=True)
class RewardSettings:
    enabled: bool
    mode: str
    farm_order: tuple[str, ...]
    war_order: tuple[str, ...]

    @property
    def order(self) -> tuple[str, ...]:
        return self.war_order if self.mode == "war" else self.farm_order


@dataclass(frozen=True)
class RewardRules:
    settings: RewardSettings
    titles: Mapping[str, np.ndarray]
    full: np.ndarray


@dataclass(frozen=True)
class Card:
    name: str
    kind: str
    full: bool
    # Where the card is tapped: its icon.
    point: Point
    score: float

    def label(self) -> str:
        return f"{self.name}(full)" if self.full else self.name


def _order(value: object, where: str) -> tuple[str, ...]:
    if type(value) is not list or not value:
        raise VisionError(f"{where}: must be a non-empty list of card names or kinds")
    for item in value:
        if item not in CARDS and item not in KINDS:
            known = ", ".join([*CARDS, *sorted(KINDS)])
            raise VisionError(f"{where}: unknown card {item!r} (known: {known})")
    return tuple(value)


def parse_reward_settings(data: Mapping[str, object], where: str) -> RewardSettings:
    keys = {"enabled", "mode", "farm_order", "war_order"}
    if set(data) != keys:
        raise VisionError(f"{where}: needs exactly the keys {', '.join(sorted(keys))}")
    enabled, mode = data["enabled"], data["mode"]
    if type(enabled) is not bool:
        raise VisionError(f"{where}: enabled must be true or false")
    if mode not in MODES:
        raise VisionError(f"{where}: mode must be one of {', '.join(MODES)}, got {mode!r}")
    return RewardSettings(
        enabled,
        str(mode),
        _order(data["farm_order"], f"{where}: farm_order"),
        _order(data["war_order"], f"{where}: war_order"),
    )


def _picture(path: Path) -> np.ndarray:
    picture = read_image(path, cv2.IMREAD_COLOR)
    if picture is None:
        raise VisionError(f"reward card picture not readable: {path}")
    return picture


def load_reward_rules(path: Path, templates_dir: Path) -> RewardRules:
    """The settings of ``path`` and the pictures that exist (a card without one is never
    recognised); raises ``VisionError`` without the "Full!" tag or any title."""
    settings = parse_reward_settings(read_layout_toml(path, "reward settings"), str(path))
    titles = {
        name: _picture(templates_dir / TEMPLATE.format(name=name))
        for name in CARDS
        if (templates_dir / TEMPLATE.format(name=name)).is_file()
    }
    full = templates_dir / FULL_TEMPLATE
    if not titles or not full.is_file():
        raise VisionError(f"reward card pictures not found below {templates_dir / 'reward'}")
    return RewardRules(settings, titles, _picture(full))


def _matches(crop: np.ndarray, picture: np.ndarray) -> list[tuple[int, int, float]]:
    """Top-left corners (in ``crop``) and scores of every match of ``picture``."""
    usual, picture = picture, scaled.fitted(crop, picture)
    dx, dy = scaled.offset(picture, usual)
    height, width = picture.shape[:2]
    if crop.shape[0] < height or crop.shape[1] < width:
        return []
    scores = cv2.matchTemplate(crop, picture, cv2.TM_CCOEFF_NORMED)
    found = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < MIN_SCORE:
            return found
        piece = crop[y : y + height, x : x + width].astype(np.float32)
        diff = float(np.abs(piece - picture.astype(np.float32)).mean())
        if scaled.allowed(diff) <= MAX_DIFF:
            found.append((x + dx, y + dy, float(score)))
        scores[max(0, y - height) : y + height, max(0, x - width) : x + width] = -1.0


def _icon_share(frame: Frame, centre: Point, hues: tuple[int, int]) -> float:
    icon = frame[
        centre.y - ICON_HALF : centre.y + ICON_HALF, centre.x - ICON_HALF : centre.x + ICON_HALF
    ]
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    lit = (hsv[:, 1] > 120) & (hsv[:, 2] > 120)
    return float((lit & (hsv[:, 0] >= hues[0]) & (hsv[:, 0] <= hues[1])).mean())


def _full(frame: Frame, title: Point, picture: np.ndarray) -> bool:
    dx, dy, width, height = FULL_BOX
    box = Region(title.x + dx, title.y + dy, width, height)
    return bool(_matches(box.crop(frame), picture))


def read_cards(frame: Frame, rules: RewardRules) -> tuple[Card, ...]:
    """The recognised cards of a reward popup during a battle, left to right."""
    if frame.shape[:2] != (SIZE.height, SIZE.width):
        return ()
    crop = TITLE_AREA.crop(frame)
    hits: list[tuple[str, Point, float]] = []
    for name, picture in rules.titles.items():
        height, width = picture.shape[:2]
        for x, y, score in _matches(crop, picture):
            title = Point(TITLE_AREA.x + x + width // 2, TITLE_AREA.y + y + height // 2)
            icon = Point(title.x, title.y + ICON_DY)
            hues = ICON_HUES.get(name)
            if hues is not None and _icon_share(frame, icon, hues) < MIN_ICON_SHARE:
                continue
            hits.append((name, title, score))
    cards = []
    for name, title, score in hits:
        if any(o != name and abs(t.x - title.x) < SAME_CARD_DX for o, t, _ in hits):
            continue
        point = Point(title.x, title.y + ICON_DY)
        if not _inside(point, CARD_AREA):
            continue
        full = _full(frame, title, rules.full)
        cards.append(Card(name, CARDS[name], full, point, score))
    return tuple(sorted(cards, key=lambda card: card.point.x))


def choose(cards: Sequence[Card], order: Sequence[str]) -> Card | None:
    """The first card ``order`` names (by name or kind) that is not full."""
    for entry in order:
        for card in cards:
            if entry in (card.name, card.kind) and not card.full:
                return card
    return None


def _inside(point: Point, area: Region) -> bool:
    return area.x <= point.x < area.x + area.w and area.y <= point.y < area.y + area.h


def check_reward_point(point: Point, size: Size) -> None:
    """Raise ``AttackError`` unless ``point`` lies where a card of the popup is."""
    if size != SIZE or not _inside(point, CARD_AREA):
        raise AttackError(f"reward card tap ({point.x}, {point.y}) is outside the cards")
