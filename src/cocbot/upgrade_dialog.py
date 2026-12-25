"""What an upgrade dialog must show before its green confirm may be tapped, per kind.

A ``DialogSpec`` is data; ``check_dialog`` makes every check of a spec on one frame, in
the order of ``SPEC_REASONS``, and returns the first that fails. Pure, no input.

* WALL_SPEC: the wall dialog of the wall bar, exactly as ``upgrade_vision.dialog_verdict``
  checks it (wall title, "None", no blue button, a green price at most the cost cap).
* MENU_SPEC: a building opened from the builder menu (e03): the title names the row's
  building and its level is the row's badge, a build time, the blue "Hammer of Building"
  allowed in its slot only (it is never a tap target), the icon of the row's resource at
  the coin's place, no "Town Hall required" hint, the green (sale) price exactly the list
  price.
* MENU_WALL_SPEC: the wall dialog of a wall's bar opened from the builder menu: as
  WALL_SPEC, but its title's yellow level must be the row's badge and its price exactly
  the list price (at most the game data's price of that level).
* HERO_SPEC: a hero (e05, the Barbarian King): as MENU_SPEC, but no blue button at all, and only
  the hero's own resource (dark elixir; the Grand Warden elixir).
* TH_SPEC: the town hall: as MENU_SPEC, gold only, a stricter title score on three looks.
  Its title mask (``menu/title_town_hall.png``) is not cut yet: no TH dialog was captured,
  so every TH dialog fails on the title until it is.

Sale gating: a row with the sale tag must show the green price, a row without it must
not. Without a sale the price is white (25.12.) and read as exactly; a red one (the storage
does not hold it) is not read (``price_unreadable``).
"""

from dataclasses import dataclass

import cv2

from cocbot.geometry import Frame, Region
from cocbot.glyphs import read_green_number, read_white_number
from cocbot.upgrade_dialog_title import name_score, read_title
from cocbot.upgrade_layout import (
    CONFIRM_AREA,
    DIALOG_FORBIDDEN,
    DIALOG_GEM_AREA,
    FULL_PRICE_STRIP,
    HALL_HINT_BOX,
    PRICE_STRIP,
    TIME_BOX,
)
from cocbot.upgrade_vision import (
    COIN_SPOT,
    GEM_LIMIT,
    MAX_BLUE_SHARE,
    MIN_GREEN_SHARE,
    MIN_HINT_RED_SHARE,
    TEXT_MAX_DIFF,
    TEXT_MIN_SCORE,
    DialogVerdict,
    blue_share,
    gem_anywhere,
    green_share,
    red_share,
    template,
    wall_title,
)
from cocbot.vision import match_in_region

TIME_NONE = "none"  # "None": a wall
TIME_SOME = "some"  # a build time ("12H", "3d")
BLUE_NEVER = "never"
BLUE_SLOT = "slot"  # only in DIALOG_FORBIDDEN["blue_confirm"], never tapped
# The rest of the dialog's lower part right of the blue slot: never blue.
BLUE_ELSEWHERE = Region(755, 600, 385, 105)
CONFIRM_ICONS = {
    "gold": "upgrade/confirm_coin.png",
    "elixir": "upgrade/confirm_drop.png",
    "dark_elixir": "upgrade/confirm_dark.png",
}
# Reader ids (``upgrade_menu_names``) of the heroes, and the resource each one costs.
HERO_IDS = frozenset(
    {
        "archer_queen",
        "barbarian_king",
        "minion_prince",
        "grand_warden",
        "royal_champion",
        "dragon_duke",
    }
)
HERO_RESOURCE = {"grand_warden": "elixir"}
WALL_ID, TOWN_HALL_ID = "wall", "town_hall"

SPEC_REASONS = (
    "resource",
    "title",
    "level",
    "time",
    "confirm_label",
    "confirm_icon",
    "gem",
    "blue_confirm",
    "hall_required",
    "sale",
    "price_unreadable",
    "price_mismatch",
    "price_over_cap",
    "price_over_storage",
)


@dataclass(frozen=True)
class DialogSpec:
    name: str
    resources: frozenset[str]
    time: str
    blue: str
    # False: the wall title templates; True: the title mask of the row's id and its level.
    named: bool
    # Which ids the title may name (``named`` only).
    ids: str
    # The price must be the list price (else: at most the cost cap).
    exact_price: bool
    hall_hint: bool
    min_title_score: float = 0.8
    # Looks at the dialog that must pass before the confirm.
    looks: int = 2


WALL_SPEC = DialogSpec(
    "wall", frozenset({"gold", "elixir"}), TIME_NONE, BLUE_NEVER, False, "wall", False, False
)
MENU_WALL_SPEC = DialogSpec(
    "menu_wall", frozenset({"gold", "elixir"}), TIME_NONE, BLUE_NEVER, False, "wall", True, True
)
MENU_SPEC = DialogSpec(
    "menu",
    frozenset({"gold", "elixir", "dark_elixir"}),
    TIME_SOME,
    BLUE_SLOT,
    True,
    "building",
    True,
    True,
)
HERO_SPEC = DialogSpec(
    "hero", frozenset({"elixir", "dark_elixir"}), TIME_SOME, BLUE_NEVER, True, "hero", True, True
)
TH_SPEC = DialogSpec(
    "town_hall", frozenset({"gold"}), TIME_SOME, BLUE_SLOT, True, "town_hall", True, True, 0.92, 3
)


def id_allowed(spec: DialogSpec, name_id: str | None) -> bool:
    """Whether the title of ``spec`` may name ``name_id``."""
    if name_id is None:
        return False
    if spec.ids == "hero":
        return name_id in HERO_IDS
    if spec.ids == "town_hall":
        return name_id == TOWN_HALL_ID
    if spec.ids == "wall":
        return name_id == WALL_ID
    return name_id not in HERO_IDS and name_id not in (WALL_ID, TOWN_HALL_ID)


def _found(frame: Frame, name: str, region: Region) -> bool:
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    if match.score < TEXT_MIN_SCORE:
        return False
    height, width = tpl.image.shape[:2]
    loc = match.location
    patch = frame[loc.y : loc.y + height, loc.x : loc.x + width]
    return float(cv2.absdiff(patch, tpl.image).mean()) <= TEXT_MAX_DIFF


def icon_at_coin_spot(frame: Frame) -> str | None:
    """The one resource whose confirm icon is at the coin's place; None: none or several."""
    found = [name for name, path in CONFIRM_ICONS.items() if _found(frame, path, COIN_SPOT)]
    return found[0] if len(found) == 1 else None


def _title(frame: Frame, spec: DialogSpec, name_id: str | None, level: int | None) -> str | None:
    """The reason the title fails ("title", "level"), or None."""
    if not spec.named:
        if not wall_title(frame):
            return "title"
        if not spec.exact_price:
            return None
        # A wall from the menu: the yellow level is the row's badge.
        return None if level is not None and read_title(frame).level == level else "level"
    if not id_allowed(spec, name_id):
        return "title"
    assert name_id is not None
    title = read_title(frame)
    # A title without its shape has no name band; one whose number is unread has one.
    if title.name_band.shape[1] <= 1 or name_score(title, name_id) < spec.min_title_score:
        return "title"
    if level is None or title.level != level:
        return "level"
    return None


def _time_ok(frame: Frame, spec: DialogSpec) -> bool:
    none = _found(frame, "upgrade/time_none_en.png", TIME_BOX)
    if spec.time == TIME_NONE:
        return none
    return not none and _found(frame, "upgrade/time_label_en.png", TIME_BOX)


def _blue_ok(frame: Frame, spec: DialogSpec) -> bool:
    if blue_share(frame, BLUE_ELSEWHERE) >= MAX_BLUE_SHARE:
        return False
    return spec.blue == BLUE_SLOT or (
        blue_share(frame, DIALOG_FORBIDDEN["blue_confirm"]) < MAX_BLUE_SHARE
    )


def check_dialog(
    frame: Frame,
    spec: DialogSpec,
    *,
    resource: str,
    storage: int | None,
    name_id: str | None = None,
    level: int | None = None,
    list_price: int | None = None,
    sale: bool = True,
    cost_cap: int | None = None,
) -> DialogVerdict:
    """Every check of ``spec`` on ``frame``; the first one that fails is the reason.

    ``resource`` pays ("gold", "elixir", "dark_elixir"); ``name_id`` and ``level`` are
    the row's reader id and badge, ``list_price`` and ``sale`` its price and sale tag;
    ``cost_cap`` bounds the price (walls: the wall cap; the town hall: the user's
    ceiling); ``storage`` is what the resource's storage holds (less any reserve)."""
    if resource not in spec.resources or (
        spec.ids == "hero" and resource != HERO_RESOURCE.get(name_id or "", "dark_elixir")
    ):
        return DialogVerdict(False, "resource")
    failed = _title(frame, spec, name_id, level)
    if failed:
        return DialogVerdict(False, failed)
    if not _time_ok(frame, spec):
        return DialogVerdict(False, "time")
    if not (
        _found(frame, "upgrade/confirm_label_en.png", CONFIRM_AREA)
        and green_share(frame, CONFIRM_AREA) >= MIN_GREEN_SHARE
    ):
        return DialogVerdict(False, "confirm_label")
    if icon_at_coin_spot(frame) != resource:
        return DialogVerdict(False, "confirm_icon")
    if gem_anywhere(frame, DIALOG_GEM_AREA) >= GEM_LIMIT:
        return DialogVerdict(False, "gem")
    if not _blue_ok(frame, spec):
        return DialogVerdict(False, "blue_confirm")
    # The red "Town Hall required" hint (its button jumps to the town hall).
    if spec.hall_hint and red_share(frame, HALL_HINT_BOX) >= MIN_HINT_RED_SHARE:
        return DialogVerdict(False, "hall_required")
    price = read_green_number(frame, PRICE_STRIP)
    if spec.exact_price and (price is not None) != sale:
        return DialogVerdict(False, "sale", price)
    if price is None:
        price = read_white_number(frame, FULL_PRICE_STRIP)
    if price is None or price <= 0:
        return DialogVerdict(False, "price_unreadable")
    if spec.exact_price and price != list_price:
        return DialogVerdict(False, "price_mismatch", price)
    if (cost_cap is None and not spec.exact_price) or (cost_cap is not None and price > cost_cap):
        return DialogVerdict(False, "price_over_cap", price)
    if storage is None or price > storage:
        return DialogVerdict(False, "price_over_storage", price)
    return DialogVerdict(True, "", price)
