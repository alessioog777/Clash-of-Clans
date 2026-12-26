import cv2
import numpy as np
import pytest
from frames import lost_frame
from plan_frames import MEMBERS, SHIFTS, icon_of, labels, profile_frame, truth
from war_game import map_frame

from cocbot import profile_layout as at
from cocbot import profile_units as pu
from cocbot.errors import VisionError

# With the digits and icons of the two other members only, the same was read
# (scripts/build_profile_looks.py, 25.12.2026): 279 of 279.


@pytest.mark.parametrize("member", MEMBERS)
def test_every_level_and_every_lock_of_three_members(member):
    profile = pu.read_profile([profile_frame(member, shift) for shift in SHIFTS])
    read = {name: unit.level if unit.unlocked else None for name, unit in profile.units.items()}
    assert read == truth(member)
    assert profile.unknown == []
    assert profile.hall == profile.at_least == labels(member)["town_hall"]


@pytest.mark.parametrize("member", MEMBERS)
@pytest.mark.parametrize("part", [0.25, 0.5, 0.75])
def test_a_page_that_rests_between_two_pixels(member, part):
    """Live on 26.12.2026 a swipe ended so: no header was found and the way out was lost."""
    frame = profile_frame(member).copy()
    page = frame[at.VIEW_TOP : at.VIEW_BOTTOM]
    move = np.array([[1, 0, 0], [0, 1, part]], np.float32)
    page[:] = cv2.warpAffine(page, move, page.shape[1::-1], borderMode=cv2.BORDER_REPLICATE)
    assert pu.scrolled(frame) in (0, 1)
    seen = [u for u in pu.read_profile([frame]).units.values() if u.unlocked is not None]
    read = [unit for unit in seen if unit.level is not None]
    assert all(unit.level == truth(member)[unit.name] for unit in read)
    assert len(read) >= sum(unit.unlocked for unit in seen) - 2 > 20


@pytest.mark.parametrize("shift", [-25, -11, 30])
def test_the_hall_is_known_wherever_the_swipe_ends(shift):
    for member in MEMBERS:
        profile = pu.read_profile([profile_frame(member, shift)])
        assert profile.hall == labels(member)["town_hall"]
    assert pu.hall_picture(profile_frame("m08", -60), -60) is None


def test_a_unit_that_was_not_seen_is_unknown_not_locked():
    profile = pu.read_profile([profile_frame("m08", 0)])
    assert profile.unit("wall_wrecker").unlocked is None
    assert set(at.SIEGES) <= set(profile.unknown)
    assert profile.level("dragon") == 12


def test_an_icon_at_the_wrong_place_is_not_believed():
    assert pu.read_unit("dragon", icon_of("m08", "pekka")) == pu.Unit("dragon")
    assert pu.read_unit("dragon", np.zeros((50, 50, 3), np.uint8)) == pu.Unit("dragon")


def test_a_badge_that_is_covered_gives_no_level():
    icon = icon_of("m08", "dragon").copy()
    icon[30:46, 8:16] = 0  # the 1 of the 12 is gone: this is no level 2
    unit = pu.read_unit("dragon", icon)
    assert (unit.unlocked, unit.level) == (True, None)


def test_three_digits_and_a_light_rim():
    assert pu.read_level(icon_of("m01", "archer_queen")) == 108
    assert pu.read_level(icon_of("m08", "electro_dragon")) == 9
    assert pu.read_unit("electro_dragon", icon_of("m01", "electro_dragon")).maxed is True
    assert pu.read_unit("electro_dragon", icon_of("m08", "electro_dragon")).maxed is False


def test_two_frames_that_disagree_make_unknown():
    a, b = profile_frame("m01"), profile_frame("m08")
    profile = pu.read_profile([a, b])
    assert profile.unit("dragon").level is None
    assert "dragon" in profile.unknown
    assert profile.hall is None


def test_other_screens_are_no_profile():
    assert pu.read_profile([map_frame(False), lost_frame()]) is None
    with pytest.raises(VisionError):
        pu.read_profile([np.zeros((10, 10, 3), np.uint8)])


def test_the_hall_that_the_units_prove():
    units = {"heroic_spell": pu.Unit("heroic_spell", True, 1), "longshot": pu.Unit("longshot")}
    assert pu.proven_hall(units) == 17
    assert pu.proven_hall({}) is None


@pytest.mark.parametrize("member", MEMBERS)
def test_no_unit_proves_more_than_the_real_hall(member):
    units = {name: pu.Unit(name, level is not None) for name, level in truth(member).items()}
    # Without the heroes and guardians: the troops, pets and siege machines alone.
    for name in (*at.HEROES, *at.GUARDIANS):
        units[name] = pu.Unit(name)
    most = {"m01": 18, "m08": 17, "m15": 13}  # nothing new comes with 19; two are not built yet
    assert pu.proven_hall(units) == most[member] <= labels(member)["town_hall"]


def test_every_unit_of_a_building_has_its_hall():
    needs = pu._unit_needs()
    assert {name: needs[name] for name in ("electro_dragon", "yeti", "dragon_rider", "root_rider",
            "thrower", "wall_wrecker", "log_launcher", "lassi", "greedy_raven")} == {
        "electro_dragon": 11, "yeti": 12, "dragon_rider": 13, "root_rider": 15, "thrower": 16,
        "wall_wrecker": 12, "log_launcher": 13, "lassi": 14, "greedy_raven": 18}  # fmt: skip
    assert "barch_squad" not in needs


def test_a_unit_that_is_not_certain_proves_nothing():
    assert pu.proven_hall({"thrower": pu.Unit("thrower"), "yeti": pu.Unit("yeti", False)}) is None
