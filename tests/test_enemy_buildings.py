"""Enemy buildings by tile, on real crops of villages whose looks are left out."""

import json

import frames
import numpy as np
import pytest
from enemy_frames import (
    CROP_VILLAGES,
    ENEMY_DATA,
    PLAIN,
    building_crops,
    foreign_templates,
    grass,
    moved,
    other_crops,
    put_building,
    shipped_templates,
)

from cocbot import enemy_buildings, enemy_cli
from cocbot.enemy_buildings import (
    KINDS,
    find_enemy_buildings,
    load_enemy_templates,
    reported,
)
from cocbot.enemy_map import EnemyMap
from cocbot.errors import VisionError
from cocbot.screencap import encode_png

# Apart far enough that no crop covers another one: 8 tiles along one side are 79 x 59 px.
SPOTS = [(tx, ty) for tx in range(5, 40, 8) for ty in range(5, 40, 8)]


def kind_of(name: str) -> str:
    return name.split("_", 1)[1]


def village(names: list[str]) -> tuple[np.ndarray, set[tuple[str, float, float]]]:
    """Crops on every second spot (so that their corners do not meet), and what is there."""
    frame, there = grass(), set()
    for name, (tx, ty) in zip(names, SPOTS[::2], strict=False):
        rule = KINDS.get(kind_of(name))
        off = 0.5 if rule is None or rule.size == 3 else 0.0
        put_building(frame, name, tx + off, ty + off)
        if rule is not None:
            there.add((reported(kind_of(name)), tx + off, ty + off))
    return frame, there


def tiles(found) -> set[tuple[str, float, float]]:
    return {(b.kind, b.tx, b.ty) for b in found}


def test_there_is_a_crop_of_every_kind():
    assert {kind_of(name) for name in building_crops()} == set(KINDS)
    assert {name[:3] for name in building_crops()} == set(CROP_VILLAGES)


@pytest.mark.parametrize("names", [("v01",), ("v02", "v07"), ("v10",)], ids="+".join)
def test_the_buildings_of_unseen_villages_are_found_on_their_tiles(names):
    crops = [name for name in building_crops() if name.startswith(names)]
    frame, there = village(crops)
    assert len(there) == len(crops)
    found = find_enemy_buildings(frame, PLAIN, foreign_templates())
    assert tiles(found) == there
    assert all(0.6 <= building.confidence <= 1 for building in found)


@pytest.mark.parametrize("name", ["v29", "v74", "v77"])
def test_air_defenses_of_a_low_level_are_found_in_unseen_villages(name):
    """Live 23.12. (18:41 and 19:15): the red-tipped ones were missed, six of six, and the
    spells went elsewhere. Half as high as the others, they have a patch of their own."""
    frame = grass()
    for spot in ((12.5, 20.5), (30.5, 16.5)):
        put_building(frame, f"{name}_low_air_defense", *spot)
    found = find_enemy_buildings(frame, PLAIN, foreign_templates())
    assert tiles(found) == {("air_defense", 12.5, 20.5), ("air_defense", 30.5, 16.5)}
    assert all(b.low for b in found)


def test_the_air_defense_with_three_dark_tubes_is_known():
    """Live 24.12. (01:03): three of the four were missed, no other village shows the look."""
    frame = grass()
    put_building(frame, "v89_low_air_defense", 12.5, 20.5)
    found = find_enemy_buildings(frame, PLAIN, shipped_templates())
    assert tiles(found) == {("air_defense", 12.5, 20.5)}
    assert found[0].low


def test_the_air_defense_of_town_hall_13_is_known():
    frame = grass()
    put_building(frame, "v67_air_defense", 12.5, 20.5)
    found = find_enemy_buildings(frame, PLAIN, shipped_templates())
    assert tiles(found) == {("air_defense", 12.5, 20.5)}
    assert not found[0].low


def test_what_is_no_wanted_building_is_not_reported():
    assert len(other_crops()) == 11
    frame, _ = village(other_crops())
    assert find_enemy_buildings(frame, PLAIN, shipped_templates()) == ()


def test_bare_grass_and_noise_hold_no_building():
    for frame in (grass(), frames.texture(5)):
        assert find_enemy_buildings(frame, PLAIN, shipped_templates()) == ()


@pytest.mark.parametrize(
    "enemy_map",
    [EnemyMap(0.969, 605, 40), EnemyMap(1.02, 581, 35), EnemyMap(1.054, 612.4, 14.6)],
    ids=lambda m: str(m.scale),
)
def test_the_tiles_do_not_depend_on_zoom_and_place(enemy_map):
    frame, there = village([n for n in building_crops() if n.startswith("v10")])
    found = find_enemy_buildings(moved(frame, enemy_map), enemy_map, foreign_templates())
    assert tiles(found) <= there
    assert len(found) >= len(there) - 1


def test_a_wrong_map_loses_buildings_instead_of_moving_them():
    frame, _ = village([n for n in building_crops() if n.startswith("v10")])
    half_a_tile = EnemyMap(1.0, 605, 33)
    assert len(find_enemy_buildings(frame, half_a_tile, foreign_templates())) <= 2


def test_two_town_halls_contradict_each_other_and_both_are_left_out():
    frame, there = village(["v07_town_hall", "v10_air_defense", "v07_town_hall"])
    found = find_enemy_buildings(frame, PLAIN, foreign_templates())
    assert tiles(found) == {b for b in there if b[0] == "air_defense"}


def test_the_labels_fit_the_kinds_and_the_field():
    labels = json.loads((ENEMY_DATA / "labels.json").read_text(encoding="utf-8"))
    assert len(labels) == 18 + 59 + 5 + 7
    allowed = {kind: {tuple(cell) for cell in enemy_buildings.cells(kind)} for kind in KINDS}
    for entry in labels:
        assert set(entry["buildings"]) <= set(KINDS)
        if "only" in entry:
            assert {reported(kind) for kind in entry["buildings"]} == set(entry["only"])
        else:
            assert len(entry["buildings"]["town_hall"]) == 1
        for kind, at in entry["buildings"].items():
            assert {tuple(tile) for tile in at} <= allowed[kind], (entry["village"], kind)


def test_a_broken_template_file_is_a_vision_error(tmp_path):
    path = tmp_path / "buildings.npz"
    with pytest.raises(VisionError):
        load_enemy_templates(path)
    np.savez(path, other=np.zeros(3))
    with pytest.raises(VisionError):
        load_enemy_templates(path)


# --- the command -------------------------------------------------------------------------


def test_the_command_lists_the_buildings_of_a_picture(tmp_path, monkeypatch, capsys):
    frame, _ = village(["v10_air_defense"])
    path = tmp_path / "enemy.png"
    path.write_bytes(encode_png(frame))
    monkeypatch.setattr(enemy_cli, "measure_enemy_map", lambda _frame, _known: PLAIN)
    assert enemy_cli.main([str(path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("map: scenery= scale=1.000 middle=600,355")
    assert lines[1].startswith("air_defense at tile 5.5,5.5 confidence=")
    assert lines[2] == "1 building(s)"


def test_the_command_says_when_the_map_is_unknown_or_the_file_is_bad(tmp_path, capsys):
    path = tmp_path / "enemy.png"
    path.write_bytes(encode_png(grass()))
    assert enemy_cli.main([str(path)]) == 0
    assert capsys.readouterr().out.startswith("map: unknown")
    path.write_bytes(encode_png(grass()[:700]))
    assert enemy_cli.main([str(path)]) != 0
    assert enemy_cli.main([str(tmp_path / "missing.png")]) != 0
    assert "error: cannot read image" in capsys.readouterr().err
