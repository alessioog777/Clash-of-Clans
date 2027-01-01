"""The layout file of a battle: map points, card taps and the buttons after a battle.

The file (``config/battle.toml``) lists every point a battle routine may tap. It is
validated as a whole when it is loaded, against rules this module fixes for a frame size
and that no edit of the file can loosen: where the map is, which parts of a battle frame
are buttons and displays (``HUD_AREAS``), where the troop bar is and where each button of
the screens after a battle is (``BUTTON_AREAS``). Nothing here taps.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from cocbot.errors import InputError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.state import Screen
from cocbot.village import _integer, _keys, _region, _table, _tables
from cocbot.vision import read_frame_size, read_layout_toml
from cocbot.wide_layouts import BATTLE
from cocbot.wide_view import hidden

log = logging.getLogger("cocbot.battle")

# Screens that show the enemy map with the troop bar: only on these a map point or a
# card may be tapped. The reward popup over a battle is not one of them.
MAP_SCREENS = frozenset({Screen.SCOUT, Screen.BATTLE, Screen.BATTLE_ACTIVE})
# Every button after a battle and the one screen it exists on. Code, not configuration.
BUTTON_SCREENS: Mapping[str, Screen] = {
    "go_home": Screen.BATTLE_RESULT,
    "notification_close": Screen.NOTIFICATION_POPUP,
    "star_bonus_claim": Screen.STAR_BONUS,
    "chest": Screen.BONUS_CHEST,
    "chest_continue": Screen.CHEST_REWARD,
    "card_pack": Screen.CARD_PACK,
}
BUTTON_NAMES = tuple(BUTTON_SCREENS)
EDGES = ("sw", "se", "nw", "ne")
# A deploy point lies at least this far out, 0 being the middle of the map and 1 its
# edge (the shipped points lie between 0.90 and 0.96).
DEPLOY_BAND_MIN = 0.75
# The area buildings can stand on is 44 by 44 tiles: its edge lies 22 tiles from the
# middle. Around it runs a border of about three tiles on which only troops are put. The
# game refuses a troop inside the red outline it draws about one tile around the
# buildings, so on a village built out to its edge every point less than about one tile
# outside that edge is refused (measured: points 0 to 0.9 tiles out were refused on such
# a village, 1.5 tiles out were taken). A deploy point therefore lies this many tiles
# outside the edge of the buildings: far enough from the red outline, not on the edge of
# the map.
BUILDABLE_TILES = 22
DEPLOY_TILES_MIN = 1.5
DEPLOY_TILES_MAX = 2.5
# A deploy point the game refused may go so many steps straight out, each about 0.9 tiles (in
# pixels). The red line lay 1.0 to 3.1 tiles outside 50 refused points of 16 battles, and the
# game takes a tap less than 0.87 tiles inside it. Three steps end 2.8 tiles out, clear of
# every display.
MAX_STEPS = 3
STEP_OUT = {"sw": (-9, 7), "se": (9, 7), "nw": (-9, -7), "ne": (9, -7)}
MAX_POINTS = 40
# The speed button of a running battle ("1x"): at most this many taps per battle, at least
# this far apart, in seconds. Code, not configuration: the file may only ask for less.
MAX_SPEED_TAPS = 3
MIN_SPEED_INTERVAL_S = 1.5
MAX_SPEED_INTERVAL_S = 60.0


@dataclass(frozen=True)
class Diamond:
    """A diamond given by its left, right and top corner (the bottom one mirrors the top)."""

    left: Point
    right: Point
    top: Point

    @property
    def center(self) -> Point:
        return Point(self.top.x, self.left.y)

    def distance(self, point: Point) -> float:
        """0 in the middle, 1 on the edge, more outside."""
        center = self.center
        half_width = (center.x - self.left.x) if point.x < center.x else (self.right.x - center.x)
        return abs(point.x - center.x) / half_width + abs(point.y - center.y) / (
            center.y - self.top.y
        )


@dataclass(frozen=True)
class FrameRules:
    """What is fixed for one frame size."""

    map: Diamond  # the largest map the file may describe
    # The area buildings can stand on, zoomed out as far as it goes (one tile is 19.8
    # pixels wide and 14.8 high): its corners lie BUILDABLE_TILES tiles from the middle.
    buildable: Diamond
    hud: tuple[Region, ...]
    troop_bar: Region
    buttons: Mapping[str, Region]
    # Where the speed button is searched, at most (the region of the file lies inside).
    speed: Region


RULES: Mapping[Size, FrameRules] = {
    Size(1200, 750): FrameRules(
        map=Diamond(Point(85, 355), Point(1135, 355), Point(600, 0)),
        buildable=Diamond(Point(165, 355), Point(1035, 355), Point(600, 29)),
        hud=(
            Region(0, 0, 270, 170),
            Region(940, 0, 260, 140),
            Region(520, 0, 160, 70),
            Region(6, 560, 149, 63),
            Region(150, 560, 500, 60),
            Region(1005, 520, 195, 100),
            Region(1110, 385, 90, 142),
            Region(0, 620, 1200, 130),
        ),
        troop_bar=Region(100, 641, 1000, 103),
        buttons={
            "go_home": Region(515, 610, 173, 73),
            "notification_close": Region(848, 183, 38, 37),
            "star_bonus_claim": Region(500, 555, 203, 73),
            "chest": Region(470, 220, 250, 270),
            "chest_continue": Region(490, 585, 197, 63),
            "card_pack": Region(510, 240, 215, 250),
        },
        # The button itself was measured at x 1120-1189, y 394-469 (captures/en/atk2), and
        # 50 pixels lower on 2026-12-23: both places lie inside.
        speed=Region(1095, 370, 105, 170),
    ),
}
HUD_AREAS: Mapping[Size, tuple[Region, ...]] = {size: rules.hud for size, rules in RULES.items()}
BUTTON_AREAS: Mapping[Size, Mapping[str, Region]] = {
    size: rules.buttons for size, rules in RULES.items()
}


@dataclass(frozen=True)
class DeployEdge:
    name: str
    points: tuple[Point, ...]
    # False: the points are mirrored from another edge and the game never accepted them.
    verified: bool


@dataclass(frozen=True)
class Button:
    name: str
    screen: Screen
    tap: Point
    rect: Region


@dataclass(frozen=True)
class SpeedSettings:
    """Whether and how often the speed button of a running battle is tapped."""

    enabled: bool
    max_taps: int
    min_interval_s: float
    # Where the button is searched; a tap lands only at its centre found in here.
    region: Region


SPEED_OFF = SpeedSettings(False, 0, MIN_SPEED_INTERVAL_S, Region(0, 0, 1, 1))


@dataclass(frozen=True)
class BattleLayout:
    map: Diamond
    inner_left: Point
    inner_right: Point
    deploy: Mapping[str, DeployEdge]
    spells: tuple[Point, ...]
    hud: tuple[Region, ...]  # the areas of the code and those of the file
    card_inset: int
    card_y: int
    buttons: Mapping[str, Button]
    size: Size
    speed: SpeedSettings = SPEED_OFF


def contains(region: Region, point: Point) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def _rules(size: Size) -> FrameRules:
    rules = RULES.get(size)
    if rules is None:
        raise InputError(f"no battle geometry is known for {size} frames: nothing is tapped")
    return rules


def check_map_point(
    point: Point,
    size: Size,
    diamond: Diamond | None = None,
    hud: tuple[Region, ...] = (),
    *,
    inside: bool = True,
) -> None:
    """Raise ``InputError`` unless ``point`` is map: inside the map the code knows (and
    inside ``diamond``, the map of the file; both not asked with ``inside`` false) and
    outside every HUD area of the code and of ``hud``, also where a 16:9 screen has it."""
    _check_area(point, size, diamond, hud, inside=inside)
    if hidden(BATTLE, point):
        raise InputError(f"map point ({point.x}, {point.y}) lies under a button of this screen")


def _check_area(
    point: Point,
    size: Size,
    diamond: Diamond | None,
    hud: tuple[Region, ...],
    *,
    inside: bool = True,
) -> None:
    """``check_map_point`` for a file, which is the same for every screen."""
    rules = _rules(size)
    if type(point.x) is not int or type(point.y) is not int:
        raise InputError(f"map point ({point.x!r}, {point.y!r}): coordinates must be integers")
    where = f"map point ({point.x}, {point.y})"
    if not contains(Region(0, 0, size.width, size.height), point):
        raise InputError(f"{where} is outside the {size} frame")
    for shape in (rules.map, diamond) if inside else ():
        if shape is not None and shape.distance(point) > 1:
            raise InputError(f"{where} is outside the map")
    for region in (*rules.hud, *hud):
        if contains(region, point):
            raise InputError(
                f"{where} lies in the HUD area [{region.x}, {region.y}, {region.w}, {region.h}]"
            )


def step_place(edge: str, home: Point, steps: int) -> Point:
    """The place ``steps`` steps straight out from the deploy point ``home`` of ``edge``."""
    dx, dy = STEP_OUT[edge]
    return Point(home.x + steps * dx, home.y + steps * dy)


def check_moved_point(point: Point, edge: str, number: int, battle: "BattleLayout") -> None:
    """Raise ``InputError`` unless point ``number`` of ``edge`` may be tapped at ``point``
    instead: a map point. One of its ``MAX_STEPS`` steps out may lie outside the map the code
    knows: that is one fixed diamond, the view differs by up to two tiles per village."""
    home = battle.deploy[edge].points[number - 1]
    step = point in [step_place(edge, home, n) for n in range(1, MAX_STEPS + 1)]
    check_map_point(point, battle.size, battle.map, battle.hud, inside=not step)


def check_deploy_point(
    point: Point,
    edge: str,
    size: Size,
    diamond: Diamond | None = None,
    hud: tuple[Region, ...] = (),
) -> None:
    """Raise ``InputError`` unless ``point`` is a map point in the outer band of the
    quarter of the map that ``edge`` names, between ``DEPLOY_TILES_MIN`` and
    ``DEPLOY_TILES_MAX`` tiles outside the area buildings can stand on. Band, quarter and
    that area are those the code knows: a smaller map in the file (``diamond``) cannot
    move the edge inwards."""
    if edge not in EDGES:
        raise InputError(f"deploy edge must be one of {', '.join(EDGES)}, got {edge!r}")
    _check_area(point, size, diamond, hud)
    shape = _rules(size).map
    center = shape.center
    south, east = point.y > center.y, point.x > center.x
    west, north = point.x < center.x, point.y < center.y
    where = f"deploy point ({point.x}, {point.y})"
    if not ((south if edge[0] == "s" else north) and (east if edge[1] == "e" else west)):
        raise InputError(f"{where} is not on the {edge} side")
    if shape.distance(point) < DEPLOY_BAND_MIN:
        raise InputError(f"{where} is too far inside the map for an edge point")
    tiles = tiles_outside(point, size)
    if tiles < DEPLOY_TILES_MIN:
        raise InputError(
            f"{where} lies {tiles:.1f} tiles outside the buildings, less than "
            f"{DEPLOY_TILES_MIN:g}: too close to the buildings"
        )
    if tiles > DEPLOY_TILES_MAX:
        raise InputError(
            f"{where} lies {tiles:.1f} tiles outside the buildings, more than "
            f"{DEPLOY_TILES_MAX:g}: too close to the edge of the map"
        )


def tiles_outside(point: Point, size: Size) -> float:
    """How many tiles ``point`` lies outside the area buildings can stand on (negative:
    inside it), measured across the nearest side of that area."""
    return (_rules(size).buildable.distance(point) - 1) * BUILDABLE_TILES


def card_tap_point(layout: BattleLayout, card: Region) -> Point:
    """Where the card with the rect ``card`` (as the troop bar reader gives it) is tapped.
    Raises ``InputError`` unless that point lies on the card and inside the troop bar."""
    point = Point(card.x + layout.card_inset, layout.card_y)
    bar = _rules(layout.size).troop_bar
    if not contains(card, point) or not contains(bar, point):
        raise InputError(f"card tap ({point.x}, {point.y}) is not on a card inside the troop bar")
    return point


def check_button(button: Button, size: Size) -> None:
    """Raise ``InputError`` unless the tap of ``button`` lies on its rect and inside the
    area the code knows for that button."""
    area = _rules(size).buttons.get(button.name)
    where = f"button {button.name!r}: tap ({button.tap.x}, {button.tap.y})"
    if area is None:
        raise InputError(f"button {button.name!r}: no area is known for it")
    if not contains(button.rect, button.tap):
        raise InputError(f"{where} is outside its rect")
    if not contains(area, button.tap):
        raise InputError(
            f"{where} is outside the area of that button [{area.x}, {area.y}, {area.w}, {area.h}]"
        )


def check_speed_point(point: Point, region: Region, size: Size) -> None:
    """Raise ``InputError`` unless ``point`` lies in ``region`` and in the area the code
    knows for the speed button."""
    area = _rules(size).speed
    if not contains(region, point) or not contains(area, point):
        raise InputError(
            f"speed button tap ({point.x}, {point.y}) is outside its area "
            f"[{area.x}, {area.y}, {area.w}, {area.h}]"
        )


def _parse_speed(value: object, size: Size, where: str) -> SpeedSettings:
    table = _table(value, where)
    _keys(table, {"speed_up", "max_taps", "min_interval_s", "region"}, where)
    enabled, interval = table["speed_up"], table["min_interval_s"]
    if type(enabled) is not bool:
        raise VisionError(f"{where} speed_up: must be true or false")
    if (
        type(interval) not in (int, float)
        or not MIN_SPEED_INTERVAL_S <= float(interval) <= MAX_SPEED_INTERVAL_S
    ):
        raise VisionError(
            f"{where} min_interval_s: must be a number in "
            f"[{MIN_SPEED_INTERVAL_S:g}, {MAX_SPEED_INTERVAL_S:g}]"
        )
    region = _region(table["region"], size, f"{where} region")
    area = RULES[size].speed
    if not (
        area.x <= region.x
        and area.y <= region.y
        and region.x + region.w <= area.x + area.w
        and region.y + region.h <= area.y + area.h
    ):
        raise VisionError(
            f"{where} region: must lie inside [{area.x}, {area.y}, {area.w}, {area.h}]"
        )
    return SpeedSettings(
        enabled,
        _integer(table["max_taps"], 0, MAX_SPEED_TAPS, f"{where} max_taps"),
        float(interval),
        region,
    )


def _point(value: object, size: Size, where: str) -> Point:
    if type(value) is not list or len(value) != 2 or any(type(v) is not int for v in value):
        raise VisionError(f"{where}: must be two integers [x, y]")
    point = Point(*value)
    if not contains(Region(0, 0, size.width, size.height), point):
        raise VisionError(f"{where}: ({point.x}, {point.y}) is outside the {size} frame")
    return point


def _points(value: object, size: Size, where: str) -> tuple[Point, ...]:
    if type(value) is not list or not 1 <= len(value) <= MAX_POINTS:
        raise VisionError(f"{where}: needs 1 to {MAX_POINTS} points")
    points = tuple(_point(item, size, f"{where}[{index}]") for index, item in enumerate(value))
    if len(set(points)) != len(points):
        raise VisionError(f"{where}: a point is listed twice")
    return points


def _parse_map(value: object, size: Size, where: str) -> tuple[Diamond, Point, Point]:
    table = _table(value, where)
    names = ("left", "right", "top", "inner_left", "inner_right")
    _keys(table, set(names), where)
    left, right, top, inner_left, inner_right = (
        _point(table[name], size, f"{where} {name}") for name in names
    )
    if not (left.y == right.y == inner_left.y == inner_right.y and top.y < left.y):
        raise VisionError(f"{where}: left and right corners share one row below the top corner")
    if not left.x < inner_left.x < top.x < inner_right.x < right.x:
        raise VisionError(
            f"{where}: the corners must run left, inner_left, top, inner_right, right"
        )
    limit = RULES[size].map
    if left.x < limit.left.x or right.x > limit.right.x or limit.distance(top) > 1:
        raise VisionError(f"{where}: the map is larger than the map known for {size} frames")
    return Diamond(left, right, top), inner_left, inner_right


def _parse_button(table: Mapping[str, object], size: Size, where: str) -> Button:
    _keys(table, {"name", "tap", "rect"}, where)
    name = table["name"]
    if type(name) is not str or name not in BUTTON_SCREENS:
        raise VisionError(f"{where}: name must be one of {', '.join(BUTTON_NAMES)}")
    where = f"{where} {name!r}"
    return Button(
        name,
        BUTTON_SCREENS[name],
        _point(table["tap"], size, f"{where} tap"),
        _region(table["rect"], size, f"{where} rect"),
    )


def load_battle_layout(path: Path, size: Size) -> BattleLayout | None:
    """Read and fully validate the battle layout file.

    The file is written for one frame size. For a backend with another frame size, or a
    frame size this module has no rules for, the result is None (and one warning).
    """
    data = read_layout_toml(path, "battle layout")
    _keys(
        data,
        {"frame_size", "map", "deploy", "spells", "hud", "cards", "button", "speed"},
        str(path),
    )
    frame_size = read_frame_size(data, path)
    if frame_size != size or size not in RULES:
        log.warning(
            "battle layout in %s is for %s frames, not %s: it is not used", path, frame_size, size
        )
        return None
    diamond, inner_left, inner_right = _parse_map(data["map"], size, f"{path}: [map]")
    hud_table = _table(data["hud"], f"{path}: [hud]")
    _keys(hud_table, {"forbidden"}, f"{path}: [hud]")
    listed = hud_table["forbidden"]
    if type(listed) is not list:
        raise VisionError(f"{path}: [hud] forbidden: must be a list of regions")
    own = tuple(
        _region(item, size, f"{path}: [hud] forbidden[{index}]")
        for index, item in enumerate(listed)
    )
    hud = (*RULES[size].hud, *(region for region in own if region not in RULES[size].hud))
    try:
        deploy: dict[str, DeployEdge] = {}
        for entry in _tables(data["deploy"], f"{path}: deploy"):
            _keys(entry, {"edge", "verified", "points"}, f"{path}: deploy")
            edge, verified = entry["edge"], entry["verified"]
            if type(edge) is not str or edge not in EDGES or edge in deploy:
                raise VisionError(f"{path}: deploy: edge must be one of {', '.join(EDGES)}, once")
            if type(verified) is not bool:
                raise VisionError(f"{path}: deploy {edge!r}: verified must be true or false")
            points = _points(entry["points"], size, f"{path}: deploy {edge!r} points")
            for point in points:
                check_deploy_point(point, edge, size, diamond, own)
            deploy[edge] = DeployEdge(edge, points, verified)
        if len(deploy) != len(EDGES):
            raise VisionError(f"{path}: deploy: every edge of {', '.join(EDGES)} is needed")
        spell_table = _table(data["spells"], f"{path}: [spells]")
        _keys(spell_table, {"points"}, f"{path}: [spells]")
        spells = _points(spell_table["points"], size, f"{path}: [spells] points")
        for point in spells:
            _check_area(point, size, diamond, own)
        cards = _table(data["cards"], f"{path}: [cards]")
        _keys(cards, {"tap_inset", "tap_y"}, f"{path}: [cards]")
        bar = RULES[size].troop_bar
        buttons: dict[str, Button] = {}
        for entry in _tables(data["button"], f"{path}: button"):
            button = _parse_button(entry, size, f"{path}: button")
            if button.name in buttons:
                raise VisionError(f"{path}: duplicate button {button.name!r}")
            check_button(button, size)
            buttons[button.name] = button
    except InputError as exc:
        raise VisionError(f"{path}: {exc}") from exc
    speed = _parse_speed(data["speed"], size, f"{path}: [speed]")
    missing = [name for name in BUTTON_NAMES if name not in buttons]
    if missing:
        raise VisionError(f"{path}: button {missing[0]!r} is missing")
    return BattleLayout(
        map=diamond,
        inner_left=inner_left,
        inner_right=inner_right,
        deploy=deploy,
        spells=spells,
        hud=hud,
        # A card is 77 pixels wide and the bar 103 high: the tap stays well inside both.
        card_inset=_integer(cards["tap_inset"], 10, 66, f"{path}: [cards] tap_inset"),
        card_y=_integer(cards["tap_y"], bar.y + 10, bar.y + bar.h - 20, f"{path}: [cards] tap_y"),
        buttons=buttons,
        size=size,
        speed=speed,
    )
