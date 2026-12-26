"""Where the own troops are: ice on enemy buildings is no troop, and a troop that the
ability of the Grand Warden protects is one.

The crops (tests/data/battle/troops, two looks about a second apart) come from battles of
25.12.2026; each is put on plain grass where it was taken."""

import logging
from pathlib import Path

import cv2
import numpy as np
import pytest

from cocbot.attack_troops import spell_point
from cocbot.geometry import Frame, Point

CROPS = Path(__file__).parent / "data" / "battle" / "troops"
VILLAGE = (Point(600, 355), 435, 326)
# The top left corner of each crop.
ICE = {"ice": (640, 200)}  # The Minion Prince freezes a group of buildings.
GOLDEN = {"golden": (390, 70)}  # An Electro Dragon in the circle of the Grand Warden.
RAGING = {"raging": (300, 150)}  # Two Electro Dragons in a Rage.


def looks(*crops: dict[str, tuple[int, int]]) -> tuple[Frame, Frame]:
    """The picture now and the one before it."""
    pictures = []
    for look in ("after", "before"):
        frame = np.full((750, 1200, 3), (60, 110, 70), np.uint8)
        for name, (x, y) in (item for crop in crops for item in crop.items()):
            data = np.fromfile(CROPS / f"{name}_{look}.jpg", np.uint8)
            crop = cv2.imdecode(data, cv2.IMREAD_COLOR)
            assert crop is not None
            frame[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        pictures.append(frame)
    return pictures[0], pictures[1]


def place(*crops: dict[str, tuple[int, int]]) -> Point:
    found = spell_point(*looks(*crops), VILLAGE, [])
    assert found is not None
    return found[0]


def test_buildings_that_turn_to_ice_are_no_troops():
    assert spell_point(*looks(ICE), VILLAGE, []) is None


def test_a_golden_dragon_is_seen():
    spot = place(GOLDEN)
    assert abs(spot.x - 445) <= 40 and abs(spot.y - 154) <= 40


@pytest.mark.parametrize("dragons", [GOLDEN, RAGING])
def test_a_spell_goes_to_the_dragons_not_to_the_ice(dragons):
    assert place(ICE, dragons) == place(dragons)


def test_a_picture_that_only_gets_brighter_shows_no_troops():
    """The flash of a spell, or gold over the buildings: every shape is still there."""
    frame, _ = looks(ICE, RAGING)
    brighter = cv2.convertScaleAbs(frame, alpha=0.6, beta=100)
    assert spell_point(brighter, frame, VILLAGE, []) is None


# Where the star of the game is seen on its way, and how wide it is there.
AT_REST = (597, 372, 172)
FLYING = (778, 458, 106)
FAR = (859, 506, 77)


def with_star(frame: Frame, star: tuple[int, int, int]) -> Frame:
    """The star with its dark edge, and a white word under it."""
    x, y, wide = star
    turns = np.arange(10) * np.pi / 5
    far = np.where(np.arange(10) % 2, 0.27, 0.53) * wide
    corners = np.stack([x + far * np.sin(turns), y - far * np.cos(turns)], axis=1)
    frame = frame.copy()
    cv2.fillPoly(frame, [corners.round().astype(np.int32)], (235, 235, 235))
    cv2.polylines(frame, [corners.round().astype(np.int32)], True, (60, 50, 50), 3)
    left, top = x - round(0.6 * wide), y + round(0.5 * wide)
    for letter in range(8):
        at = left + round(letter * 0.15 * wide)
        cv2.rectangle(frame, (at, top), (at + wide // 10, top + wide // 6), (250, 250, 250), -1)
    return frame


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


def stars(logs) -> list[str]:
    return [m for m in logs.messages if "event=attack_spell_aim status=star" in m]


@pytest.mark.parametrize("star", [AT_REST, FLYING, FAR])
@pytest.mark.parametrize("now, then", [(True, False), (False, True), (True, True)])
def test_a_spell_goes_to_the_dragon_not_to_the_star(logs, star, now, then):
    frame, before = looks(GOLDEN)
    expected = spell_point(frame, before, VILLAGE, [])
    assert expected is not None and stars(logs) == []
    frame = with_star(frame, star) if now else frame
    before = with_star(before, star) if then else before
    assert spell_point(frame, before, VILLAGE, []) == expected
    assert len(stars(logs)) == now + then


def test_a_star_that_flies_on_between_the_looks_is_left_out_in_both_places(logs):
    frame, before = looks(GOLDEN)
    expected = spell_point(frame, before, VILLAGE, [])
    found = spell_point(with_star(frame, FLYING), with_star(before, AT_REST), VILLAGE, [])
    assert found == expected and len(stars(logs)) == 2


@pytest.mark.parametrize("star", [AT_REST, FLYING])
def test_only_a_star_is_no_army(logs, star):
    frame, before = looks()
    assert spell_point(with_star(frame, star), before, VILLAGE, []) is None
    assert len(stars(logs)) == 1


@pytest.mark.parametrize("patch", [(300, 200, 172), (778, 380, 106), (597, 372, 90)])
def test_white_beside_the_way_of_the_star_or_of_another_size_stays(logs, patch):
    frame, before = looks()
    assert spell_point(with_star(frame, patch), before, VILLAGE, []) is not None
    assert stars(logs) == []


def test_a_bar_counts_again_as_soon_as_the_star_is_gone():
    frame, before = looks()
    for x in (560, 600, 640):
        cv2.rectangle(frame, (x, 350), (x + 24, 355), (20, 20, 20), -1)
        cv2.rectangle(frame, (x + 2, 352), (x + 22, 353), (60, 230, 180), -1)
    bars = spell_point(frame, before, VILLAGE, [])
    assert bars is not None
    assert spell_point(frame, with_star(before, AT_REST), VILLAGE, []) == bars


def test_a_bar_under_the_star_does_not_count():
    frame, before = looks(GOLDEN)
    expected = spell_point(frame, before, VILLAGE, [])
    frame = with_star(frame, AT_REST)
    for x in (520, 550, 580, 610, 640):
        for y in (476, 486, 496):
            cv2.rectangle(frame, (x, y), (x + 24, y + 5), (20, 20, 20), -1)
            cv2.rectangle(frame, (x + 2, y + 2), (x + 22, y + 3), (60, 230, 180), -1)
    assert spell_point(frame, before, VILLAGE, []) == expected
