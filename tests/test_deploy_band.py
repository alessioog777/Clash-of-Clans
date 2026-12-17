"""Deploy points lie in the border around the buildings, clear of the game's red outline.

Live run 3 of `cocbot attack` put every troop of its first edges on points that the game
refused: those points lay between 1.2 tiles inside and 0.9 tiles outside the area
buildings can stand on, and on a village built out to its edge the red outline in which
the game refuses troops runs about there. Only the two points 0.9 and 1.5 tiles out were
taken. ``edge_filled_nw.png`` is the north-west edge of such a village, zoomed out by the
proof of the attack routine (frame x 170..399, y 175..344; no names).
"""

import frames
import numpy as np
import pytest

from cocbot.battle_layout import (
    DEPLOY_TILES_MAX,
    DEPLOY_TILES_MIN,
    EDGES,
    RULES,
    check_deploy_point,
    load_battle_layout,
    tiles_outside,
)
from cocbot.errors import InputError
from cocbot.geometry import Point

SIZE = frames.SIZE
CROP_AT = Point(170, 175)
# The south-west points of the earlier file, used in runs 1 to 3.
EARLIER_SW = [(290, 450), (215, 375), (250, 415), (335, 485), (380, 515), (280, 455), (275, 460)]
# One tile across a side of the buildable area, in pixels (19.8 x 14.8 per tile).
TILE_PX = 12


def mirrored(point: tuple[int, int], edge: str) -> Point:
    x, y = point
    return Point(1200 - x if edge[1] == "e" else x, 710 - y if edge[0] == "n" else y)


def shipped():
    layout = load_battle_layout(frames.REPO_ROOT / "config" / "battle.toml", SIZE)
    assert layout is not None
    return layout


def red_outline(crop: np.ndarray) -> list[Point]:
    """Frame points of the red outline (and of anything as red) in the crop."""
    pixels = crop.astype(np.int32)
    blue, green, red = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    mask = (red > 120) & (green * 100 < red * 55) & (blue * 100 < red * 30)
    ys, xs = np.nonzero(mask)
    return [Point(int(x) + CROP_AT.x, int(y) + CROP_AT.y) for x, y in zip(xs, ys, strict=True)]


def test_tiles_are_counted_from_the_edge_of_the_buildable_area():
    buildable = RULES[SIZE].buildable
    for corner in (buildable.left, buildable.right, buildable.top):
        assert tiles_outside(corner, SIZE) == 0
    assert tiles_outside(Point(600, 681), SIZE) == 0
    assert tiles_outside(Point(600, 355), SIZE) == -22
    # Two tiles out along each axis of the grid, from the left corner.
    assert tiles_outside(Point(165 - 20, 355 + 15), SIZE) == pytest.approx(2.0, abs=0.05)
    assert tiles_outside(Point(165 - 20, 355 - 15), SIZE) == pytest.approx(2.0, abs=0.05)


@pytest.mark.parametrize("edge", EDGES)
def test_every_shipped_point_lies_two_tiles_outside_the_buildings(edge):
    points = shipped().deploy[edge].points
    assert len(points) == 7
    for point in points:
        assert tiles_outside(point, SIZE) == pytest.approx(2.0, abs=0.05), point
        assert DEPLOY_TILES_MIN <= tiles_outside(point, SIZE) <= DEPLOY_TILES_MAX
        check_deploy_point(point, edge, SIZE)


@pytest.mark.parametrize("edge", EDGES)
def test_the_points_refused_in_run_3_are_refused_by_the_code(edge):
    # Points 1 to 6 lay 1.2 inside to 0.9 tiles outside the buildings; 7 lay 1.5 out.
    for number, point in enumerate(EARLIER_SW, start=1):
        target = mirrored(point, edge)
        if number <= 6:
            with pytest.raises(InputError, match="too close to the buildings"):
                check_deploy_point(target, edge, SIZE)
        else:
            check_deploy_point(target, edge, SIZE)


def test_on_a_village_built_to_its_edge_the_red_outline_runs_along_that_edge():
    outline = red_outline(frames.data("battle/edge_filled_nw.png"))
    assert len(outline) > 150
    outermost = max(tiles_outside(point, SIZE) for point in outline)
    assert -0.5 < outermost < 0.5
    # The earlier points 1 to 5 lie on or inside the outline, as the game refused them.
    for point in EARLIER_SW[:5]:
        assert tiles_outside(mirrored(point, "nw"), SIZE) < outermost + 0.5


def test_every_north_west_point_lies_clear_of_the_red_outline_of_that_village():
    outline = red_outline(frames.data("battle/edge_filled_nw.png"))
    outermost = max(tiles_outside(point, SIZE) for point in outline)
    xs = np.array([point.x for point in outline])
    ys = np.array([point.y for point in outline])
    for point in shipped().deploy["nw"].points:
        assert CROP_AT.x <= point.x < 400 and CROP_AT.y <= point.y < 345
        assert tiles_outside(point, SIZE) >= outermost + DEPLOY_TILES_MIN, point
        nearest = float(np.sqrt((xs - point.x) ** 2 + (ys - point.y) ** 2).min())
        assert nearest >= 1.5 * TILE_PX, point
