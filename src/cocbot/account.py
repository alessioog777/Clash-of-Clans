"""What the bot reads about the account itself, so that nobody has to type it in.

``cocbot run`` with ``[bot] detect_account`` first looks (``account_run``): the builder menu
names the next town hall, and a tap on a storage bar at the top right opens a small window
with the line "Max:". A tap beside it closes it again. Nothing is bought.

``apply_account`` puts what was read into the configuration, only where it says "not known"
(0): a number in ``config/local.toml`` always wins. The rules of the search for a village
follow from the town hall.
"""

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.config import Config
from cocbot.counters import load_digit_templates, read_number
from cocbot.device import Device
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame, Point, Region
from cocbot.images import read_image
from cocbot.vision import TEMPLATES_DIR

log = logging.getLogger("cocbot.supervisor")

FILE = "account.json"
STORAGES = ("gold", "elixir", "dark_elixir")
MAX_TOWN_HALL = 19
LOOK_S = 0.5
TRIES = 6


@dataclass(frozen=True)
class Account:
    """0: not read."""

    town_hall: int = 0
    gold: int = 0
    elixir: int = 0
    dark_elixir: int = 0


@dataclass(frozen=True)
class Tip:
    """A storage bar and its window: where to tap, the word "Max:", the number."""

    bar: Point
    word: Region
    number: Region


# The bars end left of the green "+" of the gems and the shield, which are never tapped.
TIPS: Mapping[str, Tip] = {
    "gold": Tip(Point(1060, 34), Region(866, 50, 62, 32), Region(985, 55, 151, 21)),
    "elixir": Tip(Point(1060, 77), Region(866, 93, 62, 32), Region(985, 98, 151, 21)),
    "dark_elixir": Tip(Point(1080, 119), Region(906, 136, 62, 32), Region(1060, 141, 116, 21)),
}
WORD_SCORE = 0.85
# Free ground at the left edge between two buttons. The bar itself does not always close its
# window (25.12.): it may open again at once.
BESIDE = Point(60, 300)
# The light ground of the window, pushed away from the white digits.
_CONTRAST = 1.5


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


@cache
def _word() -> np.ndarray:
    return read_image(TEMPLATES_DIR / "account" / "max_en.png")


def tip_open(frame: Frame, name: str) -> bool:
    area = TIPS[name].word.crop(frame)
    word = scaled.fitted(area, _word())
    return float(cv2.matchTemplate(area, word, cv2.TM_CCOEFF_NORMED).max()) >= WORD_SCORE


def read_capacity(frame: Frame, name: str) -> int | None:
    """The number behind "Max:" in the open window of the storage ``name``."""
    if not tip_open(frame, name):
        return None
    strip = TIPS[name].number.crop(frame).astype(np.float32)
    clear = np.clip(255 - (255 - strip) * _CONTRAST, 0, 255).astype(np.uint8)
    value = read_number(clear, _digits())
    # Every storage of the game holds a round number.
    return value if value and value % 500 == 0 else None


def look_at_storages(
    device: Device,
    village: Callable[[Frame], bool],
    hud: Callable[[Frame], Mapping[str, int | None]],
    sleep: Callable[[float], None],
    grass: Callable[[Frame], Point | None] = lambda _frame: None,
) -> dict[str, int]:
    """What each storage holds at most. A bar is tapped only on the plain village and when
    its own counter is read there: without dark elixir the gems are in its place.

    ``grass`` finds open ground for the tap that closes a window: on a 16:9 screen a building
    may stand at ``BESIDE``, and the tap would select it."""
    found: dict[str, int] = {}
    for name in STORAGES:
        frame = device.screenshot()
        if not village(frame) or hud(frame).get(name) is None:
            log.info(format_event("account_storage", name=name, status="skipped"))
            continue
        bar = TIPS[name].bar
        device.tap(bar)
        last: int | None = None
        shown = False
        for _ in range(TRIES):
            sleep(LOOK_S)
            frame = device.screenshot()
            shown = tip_open(frame, name)
            value = read_capacity(frame, name)
            if value is not None and value == last:
                held = hud(frame).get(name)
                if held is None or held <= value:
                    found[name] = value
                break
            last = value
        if shown:
            free = grass(frame) if scaled.wide() else None
            device.tap(BESIDE if free is None else free)
            sleep(2 * LOOK_S)
        log.info(format_event("account_storage", name=name, max=found.get(name, "unknown")))
    return found


@dataclass(frozen=True)
class Search:
    """Which villages are worth an attack: gold plus elixir, and how long to look."""

    min_loot: int
    max_next: int


def search_for(town_hall: int) -> Search:
    if town_hall == 12:
        return Search(3_000_000, 60)  # over 138 villages of 23.12.
    if town_hall > 12:
        return Search(1_400_000, 40)  # the battles of town hall 19 on 24.12.
    if town_hall >= 10:
        return Search(700_000, 30)
    return Search(400_000, 20)


# All storages of town hall 12 with the town hall itself: who holds more is above it, also
# when the builder menu could not be read to its end.
MOST_GOLD_12 = 14_000_000

# What config/default.toml says; another number there or in config/local.toml was chosen.
DEFAULT_SEARCH = Search(300_000, 5)


def apply_account(config: Config, account: Account) -> Config:
    farm = config.farm
    found = tuple(n for n in STORAGES if farm.capacity(n) == 0 and getattr(account, n) > 0)
    known = {f"{name}_capacity": getattr(account, name) for name in found}
    config = replace(config, farm=replace(farm, **known, looked_up=found))
    level = account.town_hall or (13 if account.gold > MOST_GOLD_12 else 0)
    # Town hall 1 has no walls, and so no entry in the tables of the upgrades.
    if account.town_hall > 1 and config.upgrade.town_hall_level == 0:
        upgrade = replace(config.upgrade, town_hall_level=account.town_hall)
        config = replace(config, upgrade=upgrade)
    if level != 12:
        # The judgement of a village knows the buildings of town hall 12 only, and the damages
        # and hitpoints of ``[zap]`` are those of town hall 12.
        config = replace(
            config,
            opponent=replace(config.opponent, mode="off"),
            zap=replace(config.zap, mode="off"),
        )
    if not level:
        return config
    search = search_for(level)
    if config.attack.min_loot == DEFAULT_SEARCH.min_loot:
        config = replace(config, attack=replace(config.attack, min_loot=search.min_loot))
    if config.scout.max_next == DEFAULT_SEARCH.max_next:
        config = replace(config, scout=replace(config.scout, max_next=search.max_next))
    return config


def save_account(directory: Path, account: Account) -> None:
    """For the control terminal, which shows how full the storages are."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / FILE).write_text(json.dumps(asdict(account)), encoding="utf-8")
    except OSError as exc:
        log.warning(format_event("account_save_failed", error=error_text(exc)))


def load_account(directory: Path) -> Account:
    try:
        data = json.loads((directory / FILE).read_text(encoding="utf-8"))
        account = Account(**data)
    except (OSError, ValueError, TypeError, RecursionError):
        return Account()
    good = all(type(value) is int and value >= 0 for value in asdict(account).values())
    return account if good else Account()
