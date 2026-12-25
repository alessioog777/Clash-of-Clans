"""Where the upgrade routine may tap, and the loader of ``config/upgrade.toml``.

Everything that keeps a tap away from gems, shops and magic items is a constant of this
module, not configuration: the forbidden rectangles of the village HUD, the forbidden
parts of the upgrade dialog (the gold-pass banner and the blue magic-item confirm) and the
area of the green confirm button. ``check_point`` is asked before every single input.

The layout file adds only what depends on the village: the wall segments to tap, the grass
point that deselects a building and the two view probes that locate the view. Every map
point of the file is measured on the reference view: the village zoomed out as far as the
wheel at ``ZOOM_POINT`` takes it (captures/20261217-012839). The routine zooms out first;
how far that goes depends on where the camera stands, so a call maps each point from the
reference view to the view it finds (``upgrade_vision.view_fit``) and checks it again.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from cocbot.errors import UpgradeConfigError, UpgradeError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.vision import (
    Template,
    load_template,
    read_frame_size,
    read_layout_toml,
    resolve_template_path,
)

FRAME = Size(1200, 750)

# Never tapped by this feature, whatever screen is shown (x, y, w, h).
FORBIDDEN: Mapping[str, Region] = {
    # The hammer button: the shop.
    "bauen_shop": Region(1060, 615, 140, 135),
    # The builder and apprentice counters right above it (open the builder list).
    "builder_counters": Region(1060, 555, 140, 65),
    # The free offer button of the shop.
    "gratis": Region(1085, 325, 115, 100),
    # The gem counter and its green plus buttons (shop).
    "gem_and_plus": Region(995, 135, 205, 95),
    # The attack button.
    "kampf": Region(10, 585, 130, 160),
    # The chat button.
    "chat": Region(10, 325, 100, 95),
    # The event arrow beside the attack button.
    "event_arrow": Region(150, 590, 90, 80),
}
# Never tapped while the upgrade dialog is open.
DIALOG_FORBIDDEN: Mapping[str, Region] = {
    # The gold pass banner: may lead to the gold pass shop.
    "goldpass_banner": Region(558, 512, 582, 90),
    # "Confirm" with the "Hammer of Building": spends a magic item (a list-entry dialog).
    "blue_confirm": Region(558, 605, 195, 95),
}
# The red hint box of a wall level the town hall does not allow yet (the town hall must
# be upgraded first; its button lies in "goldpass_banner" above).
HALL_HINT_BOX = Region(560, 515, 578, 85)
# The green resource confirm of the dialog and the one point of it that is tapped.
CONFIRM_AREA = Region(765, 610, 207, 88)
CONFIRM_POINT = Point(868, 653)
# The red X of the dialog.
DIALOG_X_POINT = Point(1110, 57)
# Where the button bar of a selected building and its name banner are searched.
BAR_ROW = Region(120, 550, 960, 110)
BANNER_BAND = Region(200, 512, 800, 50)
# The green price above the crossed-out old price of the dialog's confirm. Every captured
# dialog of 17. to 24.12. showed such a discount.
# From the button's left edge to the icon (COIN_SPOT): "3 700 000" (d_warden) fits.
PRICE_STRIP = Region(770, 638, 155, 26)
# The white price without a discount (25.12.) stands in the middle of both lines. The strip
# starts on the darker half of the button and still holds a part of a green price.
FULL_PRICE_STRIP = Region(766, 650, 159, 40)
# "Upgrade time" and the time below it ("None" for walls).
TIME_BOX = Region(985, 615, 150, 75)
# The title line of the dialog ("Upgrade Wall to Level 11?").
TITLE_BAND = Region(60, 28, 1020, 50)
# The builder counter "F/T" above the "Build" button (read, never tapped).
BUILDER_STRIP = Region(1072, 594, 52, 26)
# Where a gem may hide in the dialog's lower right part.
DIALOG_GEM_AREA = Region(555, 600, 585, 105)

# The map above the collect safe region, between the player's name and the counters: no HUD
# there. Only an obstacle recognised there may be tapped (``ObstacleTapper``).
TOP_STRIP = Region(340, 30, 580, 85)

# The wheel is turned over the middle of the map, as in a battle.
ZOOM_POINT = Point(600, 330)
# One notch zooms by 10 %. Ten notches out reach the limit from the deepest zoom seen
# (2.6 times the reference view), one in proves the game takes the wheel, two out must
# bring the view back and two more must not move it.
ZOOM_OUT_NOTCHES = -10
ZOOM_IN_NOTCHES = 1
ZOOM_TEST_NOTCHES = -2
ZOOM_NOTCHES = (ZOOM_OUT_NOTCHES, ZOOM_IN_NOTCHES, ZOOM_TEST_NOTCHES)

# What a wall may be paid with (the elixir confirm icon upgrade/confirm_drop.png was cut
# from a live dialog on 17.12.); dark elixir does not pay for walls.
SUPPORTED_RESOURCES = ("gold", "elixir")
_KEYS = {"frame_size", "view_probe", "deselect", "wall"}
MAX_WALLS = 40
MIN_PROBE_DISTANCE = 400


@dataclass(frozen=True)
class ViewProbe:
    """A patch of static scenery (shore rocks, the forest edge) whose top-left corner lies
    at ``at`` in the reference view."""

    template: Template
    at: Point


@dataclass(frozen=True)
class WallPoint:
    name: str
    point: Point


@dataclass(frozen=True)
class UpgradeLayout:
    size: Size
    view_probes: tuple[ViewProbe, ...]
    deselect: Point
    walls: tuple[WallPoint, ...]

    def wall(self, name: str) -> WallPoint:
        for wall in self.walls:
            if wall.name == name:
                return wall
        raise UpgradeError(f"the upgrade routine has no wall point {name!r}")


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(name: str, p: Point, dialog_open: bool = False) -> Point:
    """Return ``p`` when it may be tapped; raise ``UpgradeError(name)`` inside a forbidden
    rectangle (and, with ``dialog_open``, inside a forbidden part of the dialog) or outside
    the frame."""
    whole = Region(0, 0, FRAME.width, FRAME.height)
    if type(p.x) is not int or type(p.y) is not int or not _inside(p, whole):
        raise UpgradeError(f"{name}: point ({p.x}, {p.y}) is outside the {FRAME} frame")
    areas = dict(FORBIDDEN)
    if dialog_open:
        areas.update(DIALOG_FORBIDDEN)
    for area, region in areas.items():
        if _inside(p, region):
            raise UpgradeError(f"{name}: point ({p.x}, {p.y}) lies in the forbidden area {area}")
    return p


def _fail(field: str, message: str) -> UpgradeConfigError:
    return UpgradeConfigError(f"upgrade layout {field}: {message}")


def _point(value: object, field: str) -> Point:
    if type(value) is not list or len(value) != 2 or any(type(v) is not int for v in value):
        raise _fail(field, "must be two integers [x, y]")
    return Point(*value)


def map_point_problem(
    point: Point,
    safe_region: Region,
    exclusions: Sequence[Region],
    *,
    nothing_selected: bool = False,
) -> str:
    """ "" for a point that may be tapped on the village map: inside the collect safe
    region, outside every collect exclusion, the bar and banner of a selection and every
    forbidden rectangle. Else why not. ``nothing_selected``: the caller has just seen that
    no bar is open, so the place of one is village like any other."""
    where = f"({point.x}, {point.y})"
    if not _inside(point, safe_region):
        return f"{where} is outside the safe region {safe_region}"
    for index, exclusion in enumerate(exclusions):
        if _inside(point, exclusion):
            return f"{where} lies in collect exclusion {index}"
    # A building's bar and banner open there: a map tap must never land on a bar button.
    for area, region in (("bar row", BAR_ROW), ("banner band", BANNER_BAND)):
        if _inside(point, region) and not nothing_selected:
            return f"{where} lies in the {area} of a selection"
    try:
        check_point("map point", point)
    except UpgradeError as exc:
        return str(exc)
    return ""


def check_map_point(
    field: str, point: Point, safe_region: Region, exclusions: Sequence[Region]
) -> Point:
    """``point`` when ``map_point_problem`` finds nothing, else ``UpgradeConfigError``."""
    problem = map_point_problem(point, safe_region, exclusions)
    if problem:
        raise _fail(field, problem)
    return point


def _probe(value: object, templates_dir: Path) -> ViewProbe:
    if not isinstance(value, Mapping) or set(value) != {"template", "at"}:
        raise _fail("view_probe", "every [[view_probe]] has exactly 'template' and 'at'")
    at = _point(value["at"], "view_probe.at")
    try:
        template = load_template(
            resolve_template_path(templates_dir, value["template"], "view_probe.template")
        )
        height, width = template.image.shape[:2]
        Region(at.x, at.y, width, height).require_inside(FRAME)
    except (ValueError, VisionError) as exc:
        raise _fail("view_probe", str(exc)) from exc
    return ViewProbe(template, at)


def _probes(value: object, templates_dir: Path) -> tuple[ViewProbe, ...]:
    # Two probes far apart measure the scale of the view as well as its offset.
    if type(value) is not list or len(value) != 2:
        raise _fail("view_probe", "needs exactly two [[view_probe]] entries")
    probes = tuple(_probe(table, templates_dir) for table in value)
    if abs(probes[0].at.x - probes[1].at.x) < MIN_PROBE_DISTANCE:
        raise _fail("view_probe", f"the two probes must lie {MIN_PROBE_DISTANCE} pixels apart")
    return probes


def check_resources(resources: Sequence[str]) -> tuple[str, ...]:
    """Walls are paid with gold or elixir; dark elixir is refused."""
    values = tuple(resources)
    if not values or any(value not in SUPPORTED_RESOURCES for value in values):
        raise UpgradeConfigError(
            f"upgrade.resources: only {list(SUPPORTED_RESOURCES)} pay for walls, got {list(values)}"
        )
    return values


def load_layout(
    path: Path,
    templates_dir: Path,
    safe_region: Region,
    exclusions: Sequence[Region],
    resources: Sequence[str] = SUPPORTED_RESOURCES,
) -> UpgradeLayout:
    """Read and check ``config/upgrade.toml``; ``UpgradeConfigError`` (a ``ValueError``)
    names the field. ``safe_region`` and ``exclusions`` are those of collect
    (``config/village.toml``): a map tap of this routine obeys the same rules."""
    check_resources(resources)
    try:
        data = read_layout_toml(path, "upgrade layout")
    except VisionError as exc:
        raise UpgradeConfigError(str(exc)) from exc
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise _fail(unknown[0], "unknown key")
    missing = sorted(_KEYS - set(data))
    if missing:
        raise _fail(missing[0], "missing key")
    try:
        frame_size = read_frame_size(data, path)
    except VisionError as exc:
        raise _fail("frame_size", str(exc)) from exc
    if frame_size != FRAME:
        raise _fail("frame_size", f"must be [{FRAME.width}, {FRAME.height}], got {frame_size}")
    probes = _probes(data["view_probe"], templates_dir)
    deselect = check_map_point(
        "deselect", _point(data["deselect"], "deselect"), safe_region, exclusions
    )
    tables = data["wall"]
    if type(tables) is not list or not 1 <= len(tables) <= MAX_WALLS:
        raise _fail("wall", f"needs 1 to {MAX_WALLS} [[wall]] entries")
    walls: list[WallPoint] = []
    for table in tables:
        if not isinstance(table, Mapping) or set(table) != {"name", "point"}:
            raise _fail("wall", "every [[wall]] has exactly 'name' and 'point'")
        name = table["name"]
        if type(name) is not str or not name.isidentifier() or len(name) > 20:
            raise _fail("wall.name", f"must be a short identifier, got {name!r}")
        if any(wall.name == name for wall in walls):
            raise _fail("wall.name", f"duplicate name {name!r}")
        field = f"wall {name!r} point"
        point = check_map_point(field, _point(table["point"], field), safe_region, exclusions)
        walls.append(WallPoint(name, point))
    return UpgradeLayout(FRAME, probes, deselect, tuple(walls))
