"""The buildings of a war base: crops of real ones on whole tiles of the war ground."""

import sys
from dataclasses import replace
from pathlib import Path

import enemy_frames as ef
import frames
import numpy as np
import pytest

from cocbot import war_base
from cocbot.enemy_map import EnemyMap, Scenery, load_scenery, scenery_points
from cocbot.errors import VisionError
from cocbot.geometry import Region
from cocbot.war_base import WAR_KINDS, WarBuilding, load_war_looks, load_war_reader

WAR_GRASS = (88, 153, 163)
CROPS = [
    ("w01", "town_hall", 18),
    ("w04", "town_hall", 17),
    ("w08", "town_hall", 14),
    # The same look on both newest levels.
    ("w04", "air_defense", 18),
    ("w05", "air_defense", 17),
    ("w08", "air_defense", 14),
    ("w10", "air_defense", 0),
    ("w09", "inferno_tower", None),
    ("w04", "air_sweeper", None),
    ("w03", "clan_castle", None),
]


@pytest.fixture(scope="module")
def reader():
    """The shipped reader without the looks of the bases the crops come from: every crop is
    recognised by those of another base."""
    shipped = load_war_reader()

    def without(looks, village):
        keep = looks.villages != village
        return war_base.WarLooks(
            *(row[keep] for row in (looks.patterns, looks.thresholds, looks.villages, looks.levels))
        )

    def read(frame, *villages):
        looks = dict(shipped.looks)
        for village in villages:
            looks = {kind: without(of_kind, village) for kind, of_kind in looks.items()}
        return replace(shipped, looks=looks).read_at(frame, ef.PLAIN)

    return read


def ground():
    return np.full((frames.SIZE.height, frames.SIZE.width, 3), WAR_GRASS, np.uint8)


def put(frame, village, kind, tx, ty):
    x, y = ef.PLAIN.to_pixel(tx, ty)
    left, top = round(x) - 28, round(y - WAR_KINDS[kind].height) - 28
    frame[top : top + 56, left : left + 56] = ef.crop(f"{village}_{kind}")
    return frame


@pytest.mark.parametrize("village, kind, level", CROPS)
def test_a_building_is_found_by_the_looks_of_other_bases(reader, village, kind, level):
    middle = 20.0 if WAR_KINDS[kind].size % 2 == 0 else 20.5
    base = reader(put(ground(), village, kind, middle, middle), village)
    assert [(b.kind, b.tx, b.ty) for b in base.buildings] == [(kind, middle, middle)]
    assert base.found(kind) == 1
    if level is not None:
        assert base.buildings[0].level == level
    assert base.town_hall == (level if kind == "town_hall" else None)


def test_a_town_hall_without_a_stored_look_is_unknown_and_not_another_one(reader):
    base = reader(put(ground(), "w08", "town_hall", 20, 20), "w08", "w09", "w10")
    assert base.town_hall is None and base.found("town_hall") is None
    assert base.expected("air_defense") is None


def test_bare_ground_says_nothing_and_never_zero(reader):
    base = reader(ground())
    assert base.buildings == () and base.defense_level is None
    assert {base.found(kind) for kind in war_base.REPORTED} == {None}


def test_the_expected_numbers_follow_the_town_hall(reader):
    base = reader(put(ground(), "w08", "town_hall", 20, 20))
    assert [base.expected(kind) for kind in war_base.REPORTED] == [1, 4, 3, 2, 1]


def test_old_air_defenses_are_told_from_those_of_the_level(reader):
    old = reader(put(ground(), "w10", "air_defense", 20.5, 20.5))
    new = reader(put(ground(), "w08", "air_defense", 20.5, 20.5))
    assert old.defense_level < 11.5 < new.defense_level == 14


def test_a_kind_found_more_often_than_possible_is_left_out(reader):
    frame = ground()
    for at in (12, 20, 28):
        put(frame, "w04", "air_sweeper", at, at)
    assert reader(frame).found("air_sweeper") is None


def hits(kind, *seen):
    """Hits of (confidence, level of the look) on tiles of their own."""
    return tuple(WarBuilding(kind, 5.5 * n, 5.5, *of) for n, of in enumerate(seen, 1))


@pytest.mark.parametrize(
    "seen, kept",
    [
        # As it was read: four of the base's own level and a borderline look of a farm village.
        ([(0.97, 18), (0.96, 18), (0.61, 0), (0.96, 18), (0.95, 18)], [0, 1, 3, 4]),
        # Looks of war bases go first, also when the other hit is as clear.
        ([(0.97, 18), (0.91, 0), (0.96, 18), (0.90, 18), (0.89, 18)], [0, 2, 3, 4]),
        # Only looks of farm villages: the clearly weaker one goes.
        ([(0.61, 0), (0.95, 0), (0.94, 0), (0.93, 0), (0.92, 0)], [1, 2, 3, 4]),
        # Not to be told apart.
        ([(0.95, 0), (0.95, 0), (0.94, 0), (0.76, 0), (0.70, 0)], []),
        ([(0.95, 18)] * 5, []),
    ],
)
def test_a_surplus_hit_does_not_delete_the_clear_ones(seen, kept):
    found = hits("air_defense", *seen)
    assert war_base._without_too_many(found, 18) == tuple(found[n] for n in kept)


def test_a_borderline_second_town_hall_does_not_hide_the_clear_one(monkeypatch):
    seen = hits("town_hall", (0.95, 14), (0.62, 11))
    monkeypatch.setattr(war_base, "find_war_buildings", lambda *_: seen)
    base = load_war_reader().read_at(ground(), ef.PLAIN)
    assert base.town_hall == 14 and base.found("town_hall") == 1


def put_lookalike(frame, tx, ty):
    """A small object that looks like an old air defense, from a second picture of a base."""
    x, y = ef.PLAIN.to_pixel(tx, ty)
    left, top = round(x) - 28, round(y - WAR_KINDS["low_air_defense"].height) - 28
    frame[top : top + 56, left : left + 56] = ef.crop("w02_none_1")
    return frame


def test_an_object_like_an_old_air_defense_does_not_hide_the_four_real_ones():
    shipped = load_war_reader()
    alone = shipped.read_at(put_lookalike(ground(), 20.5, 20.5), ef.PLAIN)
    assert [b.low for b in alone.buildings] == [True]
    frame = put_lookalike(put(ground(), "w01", "town_hall", 22, 22), 32.5, 32.5)
    real = {(12.5, 12.5), (12.5, 30.5), (30.5, 12.5), (26.5, 28.5)}
    for tx, ty in real:
        put(frame, "w04", "air_defense", tx, ty)
    base = shipped.read_at(frame, ef.PLAIN)
    assert {(b.tx, b.ty) for b in base.buildings if b.kind == "air_defense"} == real
    assert base.town_hall == 18 and base.defense_level >= 17


def test_the_thresholds_know_the_second_pictures_of_the_bases():
    """At this place the object lies on the pixels as in the picture it was read wrongly from."""
    frame = put_lookalike(ground(), 16.5, 23.5)
    assert load_war_reader().read_at(frame, ef.PLAIN).buildings == ()


def test_the_badge_and_the_name_of_the_clan_do_not_count(reader):
    frame = put(ground(), "w03", "clan_castle", 20.5, 20.5)
    before = reader(frame).buildings
    x, y = (round(v) for v in ef.PLAIN.to_pixel(20.5, 20.5))
    noise = np.random.default_rng(1).integers(0, 255, (1, 1, 3))
    Region(x - 12, y - 26, 24, 18).crop(frame)[:] = noise
    Region(x - 24, y - 8, 48, 6).crop(frame)[:] = noise
    assert [b.kind for b in reader(frame).buildings] == ["clan_castle"]
    assert reader(frame).buildings == before


def test_the_stored_clan_castles_show_no_badge_and_no_name():
    with np.load(war_base.WAR_LOOKS_FILE) as data:
        patches = data["clan_castle.patches"]
    assert len(patches)
    for patch in patches:
        for rows, columns in war_base._CLAN:
            assert np.ptp(patch[rows, columns]) == 0


def test_only_a_war_scenery_gives_a_base():
    reader = load_war_reader()
    assert reader.read(ef.scenery_frame("w04")).map.scenery == "war"
    assert reader.read(ef.scenery_frame("v12")) is None


def test_a_broken_looks_file_is_a_vision_error(tmp_path):
    path = tmp_path / "war.npz"
    with pytest.raises(VisionError):
        load_war_looks(path)
    np.savez(
        path, **{f"town_hall.{p}": [1] for p in ("patches", "thresholds", "villages", "levels")}
    )
    with pytest.raises(VisionError, match="not valid"):
        load_war_looks(path)


# --- the points of the scenery ---------------------------------------------------------------
@pytest.fixture
def build(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    yield __import__("build_enemy_templates")
    sys.modules.pop("build_enemy_templates", None)


def on(region, points):
    x, y = points.T
    return (
        (region.x <= x) & (x <= region.x + region.w) & (region.y <= y) & (y <= region.y + region.h)
    )


def test_the_shipped_war_points_leave_out_the_chat_button(build):
    points = load_scenery(war_base.ENEMY_DIR / "scenery_war.npz").points
    assert len(points) > 1000 and not on(build.CHAT_BUTTON, points).any()


def test_only_points_two_other_pictures_confirm_are_kept(build):
    source = frames.texture(3)
    known = EnemyMap(1.0, 600, 29)
    scenery = Scenery("war", known, *scenery_points(source))
    # The lava: this part looks different in every other picture.
    lava = Region(1080, 180, 100, 300)
    others = []
    for seed in (4, 5):
        other = source.copy()
        lava.crop(other)[:] = lava.crop(frames.texture(seed))
        others.append((other, known))
    assert on(lava, scenery.points).any() and on(build.CHAT_BUTTON, scenery.points).any()

    kept = build.confirmed(scenery, others).points
    assert len(kept) > 100
    inside = Region(lava.x + 20, lava.y + 20, lava.w - 40, lava.h - 40)
    assert not on(inside, kept).any() and not on(build.CHAT_BUTTON, kept).any()
    # The same places on another map are other places of the scenery.
    elsewhere = EnemyMap(1.0, 610, 29)
    assert len(build.confirmed(scenery, [others[0], (others[1][0], elsewhere)]).points) == 0
