"""The troop bar of the dragon army (tests/data/troop_bar/dragon: real cards of one scouted
village) and the pictures that were added for it."""

import frames
import numpy as np
import pytest

from cocbot.geometry import Point, Region
from cocbot.troop_bar import CardState, SlotKind, read_troop_bar
from cocbot.troop_cards import unit_of
from cocbot.vision import difference, match_in_region

T, P, S, H = SlotKind.TROOP, SlotKind.SPELL, SlotKind.SIEGE, SlotKind.HERO
# What the reader must say about the dragon army: kind, unit, count, x.
EXPECTED = [
    (T, "balloon", 8, 123),
    (T, "dragon", 11, 207),
    (T, "baby_dragon", 2, 291),
    (S, "wall_wrecker", None, 391),
    (H, "barbarian_king", None, 479),
    (H, "minion_prince", None, 562),
    (H, "grand_warden", None, 647),
    (P, "lightning_spell", 6, 741),
    (P, "rage_spell", 1, 824),
    (P, "earthquake_spell", 3, 908),
]
# The pictures that were cut from these cards.
NEW = ("balloon", "dragon", "baby_dragon", "minion_prince", "lightning_spell", "earthquake_spell")


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


def dragon_bar(seed: int = 0) -> np.ndarray:
    cards = [(frames.dragon_card(unit), x) for unit, x in frames.DRAGON_ARMY]
    return frames.bar_frame(seed, cards)


def best(frame: np.ndarray, card_x: int, layout, unit: str) -> tuple[float, float]:
    """(score, mean difference) of the picture of ``unit`` on the card at ``card_x``."""
    icon = next(icon for icon in layout.icons if icon.unit == unit)
    height, width = icon.template.image.shape[:2]
    slack = layout.icon_slack
    region = Region(
        card_x + icon.offset.x - slack,
        frames.CARD_TOP + icon.offset.y - slack,
        width + 2 * slack,
        height + 2 * slack,
    )
    match = match_in_region(frame, icon.template, region)
    return match.score, difference(frame, icon.template, match)


def test_the_test_data_is_complete():
    files = sorted(path.stem for path in (frames.DATA_DIR / "troop_bar" / "dragon").glob("*.png"))
    assert files == sorted(unit for unit, _ in frames.DRAGON_ARMY)
    assert all(frames.dragon_card(unit).shape == (103, 77, 3) for unit in files)
    assert {icon.unit for icon in frames.shipped_troop_bar_layout().icons} >= set(NEW)


@pytest.mark.parametrize("seed", [0, 5])
def test_the_whole_dragon_bar_is_read(layout, seed):
    bar = read_troop_bar(dragon_bar(seed), layout)
    assert bar is not None and bar.clean and bar.complete
    assert [(s.kind, s.unit, s.count, s.rect.x) for s in bar.slots] == EXPECTED
    assert all(slot.state is CardState.READY for slot in bar.slots)


@pytest.mark.parametrize(("unit", "x"), frames.DRAGON_ARMY)
def test_every_card_of_the_dragon_army_matches_its_own_picture_only(layout, unit, x):
    frame = dragon_bar()
    found = unit_of(frame, Point(x, frames.CARD_TOP), layout)
    assert found is not None and found[0].unit == unit and found[1] == x
    for icon in layout.icons:
        if icon.unit == unit:
            continue
        score, _ = best(frame, x, layout, icon.unit)
        assert score < layout.min_icon_score - 0.2, (unit, icon.unit, score)


@pytest.mark.parametrize(("unit", "x"), frames.ARMY)
def test_the_new_pictures_match_no_card_of_the_pekka_army(layout, unit, x):
    frame = frames.bar_frame(1)
    for new in NEW:
        score, _ = best(frame, x, layout, new)
        assert score < layout.min_icon_score - 0.2, (unit, new, score)
    found = unit_of(frame, Point(x, frames.CARD_TOP), layout)
    assert found is not None and found[0].unit == unit


@pytest.mark.parametrize(("unit", "x"), frames.DRAGON_ARMY)
def test_a_grey_card_of_the_dragon_army_keeps_its_name(layout, unit, x):
    # The used-up form compares brightness only: the pictures must still tell the cards
    # apart without their colours (dragon and baby dragon, the three spells).
    frame = dragon_bar()
    card = frame[frames.CARD_TOP : frames.CARD_TOP + 103, x : x + 77].astype(np.float32)
    grey = (card.mean(axis=2, keepdims=True) * 0.5).repeat(3, axis=2).astype(np.uint8)
    frame[frames.CARD_TOP : frames.CARD_TOP + 103, x : x + 77] = grey
    found = unit_of(frame, Point(x, frames.CARD_TOP), layout, grey=True)
    assert found is not None and found[0].unit == unit


def test_a_selected_card_whose_white_side_falls_between_two_columns(layout):
    """Live 26.12.: the selected Dragon was not seen, and all 7 stayed at home."""
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[600:] = frames.data("troop_bar/live/riders_dragon_selected.png")
    bar = read_troop_bar(frame, layout)
    assert bar.clean and len(bar.slots) == 10
    first, second = bar.slots[:2]
    assert (first.unit, first.count, first.state) == ("dragon", 7, CardState.SELECTED)
    assert (second.unit, second.count, second.state) == ("dragon_rider", 8, CardState.READY)


def test_the_last_spell_of_a_selected_card_is_counted(layout):
    """Live 30.12.: with 17 Dragons alone in the bar the "x1" of the selected Rage Spell was
    not read, and two spells stayed at home."""
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[600:] = frames.data("troop_bar/live/dragons_last_rage.png")
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean
    rage = [(s.count, s.state) for s in bar.slots if s.unit == "rage_spell"]
    assert rage == [(1, CardState.SELECTED), (2, CardState.READY)]
