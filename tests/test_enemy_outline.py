"""The red outline of an enemy village: free, refused and unknown tiles, holes."""

import enemy_frames as ef
import numpy as np
import outline_frames as of
import pytest

from cocbot.enemy_map import EnemyMap
from cocbot.enemy_outline import FREE, REFUSED, UNKNOWN, Hole, read_outline


def holes(outline):
    return sorted(sorted(hole.tiles) for hole in outline.holes)


def test_ground_line_and_outside_are_read_per_tile():
    outline = read_outline(of.village(), ef.PLAIN)
    assert outline.state((5, 20)) == REFUSED and outline.state((4, 20)) == FREE
    assert outline.state((20, 38)) == REFUSED and outline.state((20, 39)) == FREE
    assert outline.has_line((4, 20), (5, 20)) and outline.has_line((20, 39), (20, 38))
    assert not outline.has_line((5, 20), (6, 20)) and not outline.has_line((3, 20), (4, 20))
    assert outline.is_outside((4, 20)) and not outline.is_outside((5, 20))
    assert outline.holes == ()


def test_what_is_not_on_the_map_is_unknown():
    outline = read_outline(of.village(), ef.PLAIN)
    assert outline.state((-4, 3)) == outline.state((3, 47)) == UNKNOWN
    assert not outline.is_outside((60, 3)) and not outline.has_line((46, 3), (47, 3))
    assert not outline.has_line((4, 20), (6, 20))
    # Under the troop bar.
    assert outline.state((43, 43)) == UNKNOWN


@pytest.mark.parametrize("hole", [[(20, 18)], [(20, 18), (21, 18)], [(10, 30), (10, 31)]])
def test_a_hole_is_free_ground_with_the_line_around_it(hole):
    outline = read_outline(of.village(of.BASE - set(hole)), ef.PLAIN)
    assert holes(outline) == [hole] and not outline.is_outside(hole[0])
    assert outline.holes[0].line == {1: 4, 2: 6}[len(hole)] and outline.holes[0].missing == 0


def test_green_ground_without_a_line_is_no_hole():
    """The lawn some buildings bring along."""
    lawn = {(20, 18), (21, 18), (20, 19), (21, 19)}
    assert read_outline(of.village(of.BASE - lawn, line=False), ef.PLAIN).holes == ()


def test_free_ground_is_not_joined_over_a_tile_that_is_not_known():
    """A notch from the outside to (20, 36), an obstacle on (20, 37)."""
    notch = {(20, 36), (20, 37)}
    outline = read_outline(of.village(of.BASE - notch - {(20, 38)}, {(20, 37)}), ef.PLAIN)
    assert outline.state((20, 37)) == UNKNOWN
    assert outline.is_outside((20, 38)) and not outline.is_outside((20, 36))
    assert holes(outline) == [[(20, 36)]]
    joined = read_outline(of.village(of.BASE - notch - {(20, 38)}), ef.PLAIN)
    assert joined.is_outside((20, 36)) and joined.holes == ()


def test_a_display_over_the_ground_hides_it():
    """Tile (1, 1) lies under the countdown at the top."""
    base = {(x, y) for x in range(44) for y in range(44)}
    for refused in (base, base - {(1, 1)}):
        outline = read_outline(of.village(refused), ef.PLAIN)
        assert outline.state((1, 1)) == UNKNOWN and outline.holes == ()


def test_another_view_of_the_village_gives_the_same_tiles():
    hole = [(20, 18), (21, 18)]
    moved = EnemyMap(1.05, 575, 12)
    outline = read_outline(of.village(of.BASE - set(hole), enemy_map=moved), moved)
    assert holes(outline) == [hole]


def test_without_the_tint_there_is_no_outline():
    assert read_outline(of.village(()), ef.PLAIN) is None
    assert read_outline(np.zeros((750, 1200, 3), np.uint8), ef.PLAIN) is None
    assert read_outline(np.zeros((40, 40, 3), np.uint8), ef.PLAIN) is None


def test_the_holes_of_real_villages():
    assert holes(read_outline(*of.real("013039"))) == [[(21, 9), (21, 10), (21, 11)]]
    assert holes(read_outline(*of.real("090606"))) == [[(33, 20), (34, 20)]]


def test_a_hole_under_a_decoration_is_missed():
    """Known limit: the pumpkin of 115907 hides the ground of its 2 by 2 hole."""
    outline = read_outline(*of.real("115907"))
    assert holes(outline) == [] and outline.state((40, 10)) != FREE


@pytest.mark.parametrize(
    "ring, proven",
    [
        ((6, 0, 0), True),
        ((4, 0, 4), True),
        ((6, 1, 0), True),
        ((6, 2, 0), False),
        ((1, 0, 0), False),
        ((2, 0, 6), True),
        ((2, 0, 7), False),
        ((0, 4, 0), False),
    ],
)
def test_the_ring_decides_about_a_hole(ring, proven):
    assert Hole(((1, 1),), *ring).proven is proven


@pytest.mark.parametrize("scenery, read", [("haunted", True), ("workshop", False), ("war", False)])
def test_ground_of_another_colour_is_not_read(scenery, read):
    """The yellow grass of the workshop: free ground all around was read as refused; that
    of a war base is as red."""
    known = EnemyMap(ef.PLAIN.scale, ef.PLAIN.top_x, ef.PLAIN.top_y, scenery=scenery)
    assert (read_outline(of.village(), known) is not None) == read
