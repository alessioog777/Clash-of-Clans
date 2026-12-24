"""The map of an enemy village, measured on the scenery around the field."""

import json

import cv2
import frames
import numpy as np
import pytest
from enemy_frames import ENEMY_DATA, scenery_frame

from cocbot import enemy_map
from cocbot.enemy_map import (
    SCENERIES,
    EnemyMap,
    load_sceneries,
    load_scenery,
    measure_enemy_map,
    scenery_points,
)
from cocbot.errors import VisionError


@pytest.fixture(scope="module")
def sceneries():
    return load_sceneries()


def labelled(village: str) -> EnemyMap:
    name = "war_labels.json" if village.startswith("w") else "labels.json"
    labels = json.loads((ENEMY_DATA / name).read_text(encoding="utf-8"))
    return EnemyMap(*next(e["map"] for e in labels if e["village"] == village))


def assert_close(measured: EnemyMap | None, wanted: EnemyMap, tiles: float) -> None:
    assert measured is not None
    for corner in ((0, 0), (44, 0), (0, 44), (44, 44), (22, 22)):
        assert measured.to_tile(*wanted.to_pixel(*corner)) == pytest.approx(corner, abs=tiles)


def test_tiles_and_pixels_round_trip_and_the_corners_are_where_they_are_named():
    m = EnemyMap(1.04, 597, 26)
    for tile in ((0, 0), (44, 0), (0, 44), (21.5, 3)):
        assert m.to_tile(*m.to_pixel(*tile)) == pytest.approx(tile)
    top, right, left, bottom = (m.to_pixel(*t) for t in ((0, 0), (44, 0), (0, 44), (44, 44)))
    assert top == (597, 26)
    assert left[0] < top[0] < right[0]
    assert left[1] == pytest.approx(right[1])
    assert bottom[1] > left[1] > top[1]


# A strip of the edge is enough. These two villages differ by 1.5 % in scale and 50 px in height.
@pytest.mark.parametrize("village", ["v12", "v18"])
def test_a_real_edge_of_the_known_scenery_gives_the_map(village, sceneries):
    measured = measure_enemy_map(scenery_frame(village), sceneries)
    assert_close(measured, labelled(village), 0.1)
    assert measured.scenery == "default"
    assert measured.inliers >= enemy_map.MIN_INLIERS


# v11 and v80 are other villages than the one the scenery was taken from. Live 23.12.
# five villages had no map: no air defense was found and the spells were not aimed.
OTHERS = [
    ("v11", "pixel"),
    ("v80", "pixel"),
    ("v78", "haunted"),
    ("v81", "workshop"),
    ("v82", "winter_night"),
    # Two other bases of the war than the one its points come from; no plain picture fitted w09.
    ("w04", "war"),
    ("w09", "war"),
]


@pytest.mark.parametrize("village, name", OTHERS)
def test_the_other_sceneries_give_their_map(village, name, sceneries):
    measured = measure_enemy_map(scenery_frame(village), sceneries)
    assert_close(measured, labelled(village), 0.1)
    assert measured.scenery == name


@pytest.mark.parametrize("village, name", [("v12", "default"), *OTHERS])
def test_no_scenery_is_taken_for_another(village, name, sceneries):
    others = [s for s in sceneries if s.name != name]
    assert len(others) == len(SCENERIES) - 1
    assert measure_enemy_map(scenery_frame(village), others) is None


def test_the_usual_scenery_is_tried_first_and_the_others_only_without_it(sceneries, monkeypatch):
    tried = []
    fit = enemy_map._fit

    def spy(scenery, *seen):
        tried.append(scenery.name)
        return fit(scenery, *seen)

    monkeypatch.setattr(enemy_map, "_fit", spy)
    assert measure_enemy_map(scenery_frame("v12"), sceneries) is not None
    assert tried == ["default"]
    assert measure_enemy_map(scenery_frame("other"), sceneries) is None
    assert tuple(tried[1:]) == SCENERIES


def test_what_stands_on_the_rim_of_the_map_gives_no_scenery_points():
    frame, own = frames.texture(3), EnemyMap(1.0, 600, 29)
    points, _ = scenery_points(frame, own)
    before, _ = scenery_points(frame)

    def on_the_rim(found):
        tiles = [own.to_tile(*point) for point in found]
        return [t for t in tiles if all(-3.9 < v < 47.9 for v in t)]

    assert len(points) and on_the_rim(before) and not on_the_rim(points)


@pytest.mark.parametrize("scale, dx, dy", [(1.04, -25, 12), (1.02, 10, -30), (0.99, 20, 25)])
def test_another_zoom_and_place_is_measured(scale, dx, dy, sceneries):
    move = np.array([[scale, 0, 600 * (1 - scale) + dx], [0, scale, 355 * (1 - scale) + dy]])
    frame = cv2.warpAffine(
        scenery_frame("v12"), move, (1200, 750), flags=cv2.INTER_CUBIC, borderValue=(90, 90, 90)
    )
    base = labelled("v12")
    x, y = move @ (base.top_x, base.top_y, 1)
    assert_close(measure_enemy_map(frame, sceneries), EnemyMap(base.scale * scale, x, y), 0.1)


def warped(move: list[list[float]]) -> np.ndarray:
    return cv2.warpAffine(scenery_frame("v12"), np.array(move, float), (1200, 750))


@pytest.mark.parametrize(
    "frame",
    [
        pytest.param(lambda: scenery_frame("other"), id="another scenery"),
        pytest.param(lambda: frames.texture(3), id="noise"),
        pytest.param(lambda: np.zeros((750, 1200, 3), np.uint8), id="black"),
        pytest.param(lambda: scenery_frame("v12")[:720], id="another size"),
        pytest.param(lambda: warped([[2.4, 0, -1600], [0, 2.4, -400]]), id="zoomed in"),
        pytest.param(lambda: warped([[1, 0, -120], [0, 1, 0]]), id="moved too far"),
        pytest.param(lambda: warped([[1, -0.01, 3], [0.01, 1, -9]]), id="turned"),
    ],
)
def test_no_map_is_better_than_a_wrong_one(frame, sceneries):
    assert measure_enemy_map(frame(), sceneries) is None


def test_without_a_scenery_there_is_no_map():
    assert measure_enemy_map(scenery_frame("v12"), []) is None


def test_the_part_of_the_field_under_the_displays_is_not_counted_as_seen():
    plain = EnemyMap(1.0, 600, 29).visible_share()
    assert 0.8 < plain < 0.95
    assert EnemyMap(1.0, 600, 80).visible_share() < plain


@pytest.mark.parametrize("content", [None, b"", b"no archive"])
def test_a_broken_scenery_file_is_a_vision_error(tmp_path, content):
    path = tmp_path / "scenery_x.npz"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(VisionError):
        load_scenery(path)


def test_a_scenery_file_of_another_shape_is_a_vision_error(tmp_path):
    path = tmp_path / "scenery_x.npz"
    np.savez(path, points=np.zeros((3, 2)), descriptors=np.zeros((2, 32), np.uint8), map=[1, 2, 3])
    with pytest.raises(VisionError, match="no scenery"):
        load_scenery(path)
