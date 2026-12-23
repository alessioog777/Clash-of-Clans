"""How hard a village is, from pictures put together of real crops."""

from dataclasses import replace

import cv2
import enemy_frames as ef
import numpy as np
import pytest

from cocbot.enemy_buildings import KINDS
from cocbot.enemy_map import CANONICAL_TOP, TILE_X, TILE_Y
from cocbot.enemy_strength import (
    AIR_DEFENSE,
    EAGLE,
    MANY_BLUE,
    STRENGTH_FILE,
    Strength,
    blue_walls,
    judge,
    load_strength_looks,
)
from cocbot.errors import VisionError

LOOKS = load_strength_looks()
with np.load(STRENGTH_FILE) as _data:
    STORED = {name: _data[name] for name in _data.files}
UNLOADED = np.flatnonzero(STORED["eagle.unloaded"])
LOADED = np.flatnonzero(~STORED["eagle.unloaded"])
BLUE = (210, 120, 40)


def put_look(frame, kind: str, patch, tx: float, ty: float) -> None:
    """A stored patch (half size) where ``cut_patches`` cuts the one of that tile."""
    hw, hh = KINDS[kind].half
    x = CANONICAL_TOP.x + (tx - ty) * TILE_X
    y = CANONICAL_TOP.y + (tx + ty) * TILE_Y - KINDS[kind].height
    left = 2 * (round(x / 2 - 0.25) - hw) + int(ef.PLAIN.top_x) - CANONICAL_TOP.x
    top = 2 * (round(y / 2 - 0.25) - hh) + int(ef.PLAIN.top_y) - CANONICAL_TOP.y
    frame[top : top + 4 * hh, left : left + 4 * hw] = patch.repeat(2, 0).repeat(2, 1)


def village(*, town_hall=True, eagle=None, defenses=()):
    frame = ef.grass()
    if town_hall:
        ef.put_building(frame, "v07_town_hall", 22, 22)
    if eagle is not None:
        put_look(frame, EAGLE, STORED["eagle.patches"][eagle], 30, 14)
    for index, spot in zip(defenses, [(14.5, 14.5), (14.5, 30.5), (30.5, 30.5)], strict=False):
        put_look(frame, AIR_DEFENSE, STORED["defense.patches"][index], *spot)
    return frame


def judged(frame, looks=LOOKS, enemy_map=ef.PLAIN):
    return judge(frame, enemy_map, ef.shipped_templates(), looks)


def walls(frame, rows: int = 12) -> None:
    """Thin blue lines like level 13 walls."""
    for n in range(rows):
        cv2.line(frame, (350, 260 + 12 * n), (800, 260 + 12 * n), BLUE, 2)


def strong(count=3) -> list[int]:
    return [int(i) for i in np.flatnonzero(STORED["defense.levels"] >= 12)[:count]]


def test_an_unloaded_eagle_of_an_unseen_village_makes_it_good():
    found = [
        judged(
            village(eagle=i, defenses=strong()),
            LOOKS.without(str(STORED["eagle.villages"][i])),
        )
        for i in UNLOADED
    ]
    # Two of the eight have a level of which there is one look only: not told apart.
    assert [f.eagle_unloaded for f in found].count(True) == 6
    assert False not in [f.eagle_unloaded for f in found]
    assert all((f.strength is Strength.GOOD) == bool(f.eagle_unloaded) for f in found)


def test_a_loaded_eagle_is_never_taken_for_an_unloaded_one():
    states = [
        judged(village(eagle=i), LOOKS.without(str(STORED["eagle.villages"][i]))).eagle_unloaded
        for i in LOADED[::4]
    ]
    assert True not in states and False in states


def test_weak_air_defenses_make_a_village_good_and_strong_ones_do_not():
    old = np.flatnonzero(STORED["defense.levels"] == 10)[:3]
    assert judged(village(defenses=old)).weak_defenses is True
    assert judged(village(defenses=old)).strength is Strength.GOOD
    found = judged(village(defenses=strong()))
    assert found.weak_defenses is False
    assert found.strength is Strength.MIDDLE


@pytest.mark.parametrize("others", [0, 1])
def test_air_defenses_of_a_low_level_are_weak_whatever_the_stored_looks_say(others):
    frame = village(defenses=strong(others))
    for spot in ((12.5, 24.5), (24.5, 12.5)):
        ef.put_building(frame, "v74_low_air_defense", *spot)
    strongest = replace(LOOKS, levels=np.full_like(LOOKS.levels, 13))
    found = judged(frame, strongest)
    assert sum(b.low for b in found.buildings) == 2
    assert found.weak_defenses is True and found.strength is Strength.GOOD


def test_no_air_defense_means_old_ones_only_beside_a_known_town_hall():
    assert judged(village()).strength is Strength.GOOD
    unknown = judged(village(town_hall=False))
    # Live 23.12.: a town hall 13 with snow on it, none of its air defenses recognised, was
    # taken for an easy village; the attack ended with 46 % and no star.
    assert unknown.known_town_hall is False and unknown.weak_defenses is None
    assert unknown.strength is Strength.BAD


def test_an_unknown_town_hall_is_bad_even_with_an_unloaded_eagle():
    found = judged(village(town_hall=False, eagle=UNLOADED[0]))
    assert found.eagle_unloaded is True and found.strength is Strength.BAD


def test_blue_walls_make_a_strong_village_bad_but_not_a_weak_one():
    frame = village(defenses=strong())
    walls(frame)
    assert judged(frame).strength is Strength.BAD
    weak = village(eagle=UNLOADED[0], defenses=strong())
    before = judged(weak)
    assert before.strength is Strength.GOOD and before.blue < MANY_BLUE


def test_only_thin_blue_counts_as_walls():
    frame = ef.grass()
    assert blue_walls(frame) == 0
    cv2.rectangle(frame, (560, 300), (640, 380), BLUE, -1)  # a town hall, water
    assert blue_walls(frame) < 500
    walls(frame)
    assert blue_walls(frame) > MANY_BLUE


def test_without_a_map_a_village_is_middle_whatever_is_blue():
    """Live 23.12.: another scenery, a winter night with a blue floor, was taken for walls."""
    frame = village()
    walls(frame)
    found = judged(frame, enemy_map=None)
    assert found.blue > MANY_BLUE and found.strength is Strength.MIDDLE
    assert (found.eagle_unloaded, found.weak_defenses, found.known_town_hall) == (None,) * 3


def test_a_broken_file_is_refused(tmp_path):
    with pytest.raises(VisionError, match="cannot read"):
        load_strength_looks(tmp_path / "none.npz")
    for name, value in (
        ("eagle.unloaded", np.ones_like(STORED["eagle.unloaded"])),
        ("defense.levels", STORED["defense.levels"][:-1]),
        ("eagle.patches", STORED["eagle.patches"][:, 1:]),
    ):
        path = tmp_path / "broken.npz"
        np.savez(path, **{**STORED, name: value})
        with pytest.raises(VisionError):
            load_strength_looks(path)


def test_a_blue_floor_is_no_wall_when_its_scenery_is_known():
    frame = village(defenses=strong())
    walls(frame, rows=4)
    on_grass = judged(frame, enemy_map=replace(ef.PLAIN, scenery="pixel"))
    assert on_grass.known_town_hall and on_grass.strength is Strength.BAD
    found = judged(frame, enemy_map=replace(ef.PLAIN, scenery="winter_night"))
    assert found.blue > MANY_BLUE and found.strength is Strength.MIDDLE
