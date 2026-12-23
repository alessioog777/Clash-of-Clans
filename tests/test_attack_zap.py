"""Lightning and earthquakes on air defenses: which fall, with how many spells."""

import pytest

from cocbot.attack_zap import (
    EARTHQUAKE,
    LIGHTNING,
    Zap,
    ZapTarget,
    _useful_quakes,
    bolts_needed,
    plan_zaps,
    quake_share,
)
from cocbot.errors import InputError
from cocbot.geometry import Point

A, B, C = Point(500, 300), Point(600, 350), Point(700, 300)


def ad(point, hitpoints=1400.0) -> ZapTarget:
    return ZapTarget(point, hitpoints)


def down(zaps, targets, damage, first) -> int:
    """Independent count of the targets whose damage reaches their hitpoints."""
    fallen = 0
    for target in targets:
        mine = {z.unit: z.count for z in zaps if z.point == target.point}
        shares = [first, first / 3, first / 5, first / 7][: mine.get(EARTHQUAKE, 0)]
        done = target.hitpoints * sum(shares) + damage * mine.get(LIGHTNING, 0)
        fallen += done >= target.hitpoints
    return fallen


def test_further_earthquakes_take_less():
    assert quake_share(0.29, 0) == 0
    assert quake_share(0.29, 1) == pytest.approx(0.29)
    assert quake_share(0.29, 3) == pytest.approx(0.29 * (1 + 1 / 3 + 1 / 5))
    assert quake_share(1.0, 4) == 1.0


def test_lightning_alone():
    assert bolts_needed(1400, 480, 0, 0) == 3
    # Exactly the hitpoints is too close: one more.
    assert bolts_needed(1440, 480, 0, 0) == 4
    assert plan_zaps([ad(A), ad(B)], bolts=6, damage=480) == [
        Zap(LIGHTNING, A, 3),
        Zap(LIGHTNING, B, 3),
    ]


def test_the_army_of_the_bot_takes_two_air_defenses_of_town_hall_twelve():
    targets = [ad(A), ad(B), ad(C)]
    zaps = plan_zaps(targets, bolts=6, damage=480, quakes=3, first=0.29)
    assert down(zaps, targets, 480, 0.29) == 2


def test_one_earthquake_each_makes_room_for_a_third():
    targets = [ad(A), ad(B), ad(C)]
    zaps = plan_zaps(targets, bolts=6, damage=560, quakes=3, first=0.29)
    assert zaps == [z for p in (A, B, C) for z in (Zap(EARTHQUAKE, p, 1), Zap(LIGHTNING, p, 2))]
    assert down(zaps, targets, 560, 0.29) == 3


def test_earthquakes_that_save_no_lightning_are_not_tried():
    # 1428 of 1400 hitpoints: 3 bolts of 480; three earthquakes of 25 % make it 2.
    assert _useful_quakes(1400, 480, 0.25, 20) == [0, 3]
    targets = [ad(Point(400 + 40 * n, 300)) for n in range(5)]
    zaps = plan_zaps(targets, bolts=6, damage=480, quakes=20, first=0.25)
    assert down(zaps, targets, 480, 0.25) == 3


def test_nothing_is_dropped_that_leaves_the_building_standing():
    assert plan_zaps([ad(A, 8000)], bolts=6, damage=480, quakes=3, first=0.29) == []
    assert plan_zaps([], bolts=6, damage=480) == []
    assert plan_zaps([ad(A)], bolts=0, damage=480) == []


def test_the_weak_one_is_taken_when_only_one_falls():
    zaps = plan_zaps([ad(A, 2150), ad(B, 900)], bolts=3, damage=480)
    assert zaps == [Zap(LIGHTNING, B, 2)]


def test_never_more_spells_than_the_army_has():
    for bolts in range(12):
        for quakes in range(5):
            targets = [ad(A, 1500), ad(B, 1300), ad(C, 1100), ad(Point(1, 2), 1850)]
            zaps = plan_zaps(targets, bolts=bolts, damage=400, quakes=quakes, first=0.25)
            assert sum(z.count for z in zaps if z.unit == LIGHTNING) <= bolts
            assert sum(z.count for z in zaps if z.unit == EARTHQUAKE) <= quakes
            assert down(zaps, targets, 400, 0.25) == len({z.point for z in zaps})


@pytest.mark.parametrize(
    "bad",
    [
        {"bolts": -1},
        {"bolts": True},
        {"bolts": 21},
        {"quakes": 1.0},
        {"damage": 0},
        {"damage": float("nan")},
        {"first": 1.1},
        {"first": float("nan")},
    ],
)
def test_wrong_numbers_are_refused(bad):
    with pytest.raises(InputError):
        plan_zaps([ad(A)], **{"bolts": 6, "damage": 480, **bad})


def test_wrong_targets_are_refused():
    for targets in ([ad(A, 0)], [ad(A, float("nan"))], [ad(A)] * 6):
        with pytest.raises(InputError):
            plan_zaps(targets, bolts=6, damage=480)
