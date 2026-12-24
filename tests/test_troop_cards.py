"""The cards a battle has changed, on real crops (tests/data/troop_bar/states)."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest

from cocbot.geometry import Region
from cocbot.troop_bar import (
    CardState,
    Slot,
    SlotKind,
    TroopBar,
    confirm_bar,
    read_troop_bar,
    with_known_units,
)
from cocbot.troop_cards import shows_white_line

T, P, S, H = SlotKind.TROOP, SlotKind.SPELL, SlotKind.SIEGE, SlotKind.HERO
READY, SELECTED, EMPTY = CardState.READY, CardState.SELECTED, CardState.EMPTY
DEPLOYED, SPENT = CardState.DEPLOYED, CardState.SPENT
# Every crop: what the reader must say about it (kind, unit, count, state).
STATES = {
    "pekka_selected": (T, "pekka", 11, SELECTED),
    "archer_selected": (T, "archer", 5, SELECTED),
    "barbarian_king_selected": (H, "barbarian_king", None, SELECTED),
    # Scaled back, her picture missed the icon limits (difference 14.6 over 14): the live
    # dragon battle of 2026-12-21 lost her card right after the tap. Her picture scaled
    # up like the card is found (captures of 2026-12-16).
    "archer_queen_selected": (H, "archer_queen", None, SELECTED),
    "rage_spell_selected": (P, "rage_spell", 1, SELECTED),
    # Its picture hangs over the left side of the white outline.
    "overgrowth_spell_selected": (P, "overgrowth_spell", 5, SELECTED),
    # The dragon army (the second live battle, 2026-12-21). A selected card has a lighter
    # header: scaled by area, the black outline under the "7" of the Balloons faded and the
    # count was not read, so the bot took the first deployed Balloon for no effect.
    "balloon_selected": (T, "balloon", 8, SELECTED),
    "balloon_selected_x7": (T, "balloon", 7, SELECTED),
    "dragon_selected": (T, "dragon", 7, SELECTED),
    "lightning_spell_selected": (P, "lightning_spell", 4, SELECTED),
    "earthquake_spell_selected": (P, "earthquake_spell", 2, SELECTED),
    "pekka_empty": (T, "pekka", 0, EMPTY),
    "rage_spell_empty": (P, "rage_spell", 0, EMPTY),
    # Its grey rim starts 3 pixels right of its picture (dragon army, 2026-12-21).
    "earthquake_spell_empty": (P, "earthquake_spell", 0, EMPTY),
    # The picture of a deployed card changes: its unit is not read.
    "barbarian_king_deployed": (H, None, None, DEPLOYED),
    "wall_wrecker_deployed": (S, None, None, DEPLOYED),
    "barbarian_king_spent": (H, None, None, SPENT),
    "grand_warden_spent": (H, None, None, SPENT),
    "wall_wrecker_spent": (S, None, None, SPENT),
}
# The bar in the middle of the battle these crops come from, left to right.
BATTLE = [
    ("archer_selected", 118),
    ("pekka_empty", 203),
    ("wall_wrecker_deployed", 302),
    ("barbarian_king_spent", 390),
    ("grand_warden_spent", 558),
    ("rage_spell_empty", 745),
]


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


def facts(bar: TroopBar | None) -> list[tuple]:
    assert bar is not None
    return [(slot.kind, slot.unit, slot.count, slot.state, slot.rect.x) for slot in bar.slots]


def one_card(name, x: int = 400, seed: int = 3) -> np.ndarray:
    return frames.put_state_card(frames.enemy_frame(seed, battle=True), name, x)


def test_the_test_data_is_complete():
    files = sorted(path.stem for path in (frames.DATA_DIR / "troop_bar/states").glob("*.png"))
    assert files == sorted(STATES)
    assert all(frames.state_card(name).shape == (140, 86, 3) for name in files)


@pytest.mark.parametrize("name", sorted(STATES))
@pytest.mark.parametrize("x", [131, 400, 1001])
def test_every_form_of_a_card_is_read(layout, name, x):
    bar = read_troop_bar(one_card(name, x), layout)
    assert bar is not None and bar.clean
    (slot,) = bar.slots
    assert (slot.kind, slot.unit, slot.count, slot.state) == STATES[name]
    assert abs(slot.rect.x - x) <= 1
    assert (slot.rect.y, slot.rect.w, slot.rect.h) == (641, 77, 103)
    assert slot.selected is (STATES[name][3] is SELECTED)


def test_a_bar_in_the_middle_of_a_battle(layout):
    frame = frames.enemy_frame(4, battle=True)
    frames.put_cards(frame, [("archer_queen", 474), ("overgrowth_spell", 652)])
    for name, x in BATTLE:
        frames.put_state_card(frame, name, x)
    bar = read_troop_bar(frame, layout)
    assert facts(bar) == [
        (T, "archer", 5, SELECTED, 119),
        (T, "pekka", 0, EMPTY, 203),
        (S, None, None, DEPLOYED, 302),
        (H, None, None, SPENT, 389),
        (H, "archer_queen", None, READY, 474),
        (H, None, None, SPENT, 557),
        (P, "overgrowth_spell", 5, READY, 652),
        (P, "rage_spell", 0, EMPTY, 745),
    ]
    assert bar.clean and bar.complete
    assert [slot.index for slot in bar.slots] == list(range(1, 9))
    assert confirm_bar(bar, bar) == bar


@pytest.mark.parametrize("name", sorted(STATES))
def test_a_dimmed_card_is_not_read(layout, name):
    # The reward popup dims the whole frame to about half: nothing may be claimed then.
    frame = (one_card(name).astype(np.float32) * 0.5).astype(np.uint8)
    assert read_troop_bar(frame, layout) is None


def test_a_white_line_without_the_sides_of_the_outline_is_no_selected_card(layout):
    crop = frames.state_card("pekka_selected").copy()
    # Paint over the two sides of the outline, keep its top.
    crop[40:, :8] = crop[40:, 8:9]
    crop[40:, 78:] = crop[40:, 77:78]
    bar = read_troop_bar(one_card(crop), layout)
    assert bar is None or all(slot.state is not SELECTED for slot in bar.slots)


@pytest.mark.parametrize("name", sorted(STATES))
def test_the_loose_look_for_the_white_line_sees_every_selected_card(name):
    faint = np.minimum(one_card(name), 210)
    assert shows_white_line(faint, 641) is (STATES[name][3] is SELECTED)
    # The badge of the clan castle leaves 42 columns of the line.
    faint[636:638, :400] = 0
    faint[636:638, 438:] = 0
    assert shows_white_line(faint, 641) is (STATES[name][3] is SELECTED)


def test_a_selected_card_without_its_top_line_is_not_found(layout):
    crop = frames.state_card("pekka_selected").copy()
    crop[24:29] = crop[20:21]
    bar = read_troop_bar(one_card(crop), layout)
    assert bar is None or all(slot.state is not SELECTED for slot in bar.slots)


def test_a_selected_card_with_an_unknown_rim_has_no_kind_and_no_count(layout):
    crop = frames.state_card("pekka_selected").copy()
    crop[132:134, 10:60] = (90, 200, 90)
    bar = read_troop_bar(one_card(crop), layout)
    assert facts(bar) == [(None, None, None, SELECTED, 399)]
    assert not bar.complete


def grey(image: np.ndarray, gain: float = 0.5) -> np.ndarray:
    """``image`` the way the game draws a used-up card: without colour and darker."""
    flat = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32) * gain
    return cv2.cvtColor(flat.astype(np.uint8), cv2.COLOR_GRAY2BGR)


def test_a_grey_card_is_empty_only_with_the_count_zero(layout):
    frame = frames.enemy_frame(5, battle=True)
    frames.put_cards(frame, [(grey(frames.troop_card("archer")), 300)])
    # A grey card that still says "x5" is a form nobody has seen: no count at all.
    assert facts(read_troop_bar(frame, layout)) == [(T, "archer", None, EMPTY, 300)]


def test_a_grey_card_with_an_unknown_picture_has_no_kind(layout):
    card = frames.troop_card("pekka").copy()
    card[23:80, 6:70] = card[40, 20]
    frame = frames.enemy_frame(5, battle=True)
    frames.put_cards(frame, [(grey(card), 300)])
    bar = read_troop_bar(frame, layout)
    assert facts(bar) == [(None, None, None, EMPTY, 300)]
    assert not bar.complete


def test_a_grey_hero_at_the_height_of_an_untouched_card_is_not_named(layout):
    # Seen: a spent hero is a deployed card. An untouched-size grey hero is unknown, and
    # its picture must not make it a hero with nothing left.
    frame = frames.enemy_frame(5, battle=True)
    frames.put_cards(frame, [(grey(frames.troop_card("barbarian_king"), 0.8), 300)])
    assert facts(read_troop_bar(frame, layout)) == [(None, None, None, EMPTY, 300)]


def test_a_card_with_a_grey_rim_and_a_coloured_inside_is_no_grey_card(layout):
    card = frames.troop_card("pekka").copy()
    card[90:] = grey(card[90:])
    frame = frames.enemy_frame(5, battle=True)
    frames.put_cards(frame, [(card, 300)])
    assert read_troop_bar(frame, layout) is None


@pytest.mark.parametrize("name", ["barbarian_king_deployed", "wall_wrecker_deployed"])
def test_a_deployed_card_needs_the_rim_colours_of_its_kind(layout, name):
    crop = frames.state_card(name).copy()
    crop[125:] = np.clip(crop[125:].astype(np.int16) + (0, 40, 0), 0, 255).astype(np.uint8)
    assert read_troop_bar(one_card(crop), layout) is None


def test_two_forms_at_one_place_are_unclear(layout):
    frame = frames.enemy_frame(6, battle=True)
    frames.put_state_card(frame, "pekka_empty", 400)
    frames.put_cards(frame, [("archer", 470)])
    bar = read_troop_bar(frame, layout)
    assert bar is not None and not bar.clean and not bar.complete
    assert all(slot.state is None and slot.count is None for slot in bar.slots)


# --- the unit of a card that no longer shows its picture ----------------------------------


def bar_of(*slots: tuple, clean: bool = True) -> TroopBar:
    return TroopBar(
        tuple(
            Slot(index, Region(x, 641, 77, 103), kind, unit, count, state)
            for index, (kind, unit, count, state, x) in enumerate(slots, 1)
        ),
        clean,
    )


REFERENCE = bar_of(
    (T, "archer", 5, READY, 118),
    (S, "wall_wrecker", None, READY, 302),
    (H, "barbarian_king", None, READY, 390),
)


def test_known_units_are_carried_over_by_place():
    now = bar_of((T, "archer", 3, SELECTED, 119), (H, None, None, DEPLOYED, 391))
    assert with_known_units(now, REFERENCE) == bar_of(
        (T, "archer", 3, SELECTED, 119), (H, "barbarian_king", None, DEPLOYED, 391)
    )
    unnamed = bar_of((None, None, None, EMPTY, 118), (S, None, None, SPENT, 300))
    assert with_known_units(unnamed, REFERENCE) == bar_of(
        (T, "archer", None, EMPTY, 118), (S, "wall_wrecker", None, SPENT, 300)
    )


def test_known_units_are_not_carried_to_another_bar():
    assert with_known_units(None, REFERENCE) is None
    assert with_known_units(REFERENCE, None) is None
    # A card where the reference has none (not even one or two cards to the left), more
    # than two pixels away, or whose kind contradicts the card there: it keeps what it
    # read (a card the game added), and no unit is carried over.
    for alone in (
        bar_of((H, None, None, DEPLOYED, 440)),
        bar_of((H, None, None, DEPLOYED, 393)),
        bar_of((S, None, None, DEPLOYED, 390)),
        bar_of((T, "pekka", 2, READY, 118)),
    ):
        assert with_known_units(alone, REFERENCE) == alone
    # A unit of the reference read where it cannot be: no bar.
    assert with_known_units(bar_of((T, "archer", 2, READY, 300)), REFERENCE) is None
    assert with_known_units(bar_of((T, "archer", 2, READY, 60)), REFERENCE) is None
    # Out of order: the King left of the Archers.
    backwards = bar_of((H, "barbarian_king", None, SELECTED, 118), (T, "archer", 5, READY, 202))
    assert with_known_units(backwards, REFERENCE) is None
    unclear = replace(REFERENCE, clean=False)
    assert with_known_units(REFERENCE, unclear) is None
    assert with_known_units(unclear, REFERENCE) is None


def test_known_units_follow_the_cards_when_the_game_adds_one_in_front():
    # Every card one card (84 pixels) to the right, an unknown card in front of them.
    now = bar_of(
        (None, None, None, READY, 118),
        (T, "archer", 3, READY, 202),
        (S, None, None, DEPLOYED, 386),
        (H, None, None, DEPLOYED, 474),
    )
    assert with_known_units(now, REFERENCE) == bar_of(
        (None, None, None, READY, 118),
        (T, "archer", 3, READY, 202),
        (S, "wall_wrecker", None, DEPLOYED, 386),
        (H, "barbarian_king", None, DEPLOYED, 474),
    )
    # A card added between the Wall Wrecker and the King moves the King only.
    between = bar_of((T, "archer", 3, READY, 118), (H, None, None, DEPLOYED, 474))
    assert with_known_units(between, REFERENCE).slot("barbarian_king").rect.x == 474
    # Without a named card the smaller shift wins: the King where it was.
    assert with_known_units(bar_of((H, None, None, DEPLOYED, 391)), REFERENCE) == bar_of(
        (H, "barbarian_king", None, DEPLOYED, 391)
    )


def test_a_real_read_gets_its_units_from_the_untouched_bar(layout):
    before = read_troop_bar(frames.bar_frame(1, battle=True), layout)
    frame = frames.bar_frame(1, battle=True)
    frame[600:] = frames.enemy_frame(1, battle=True)[600:]
    frames.put_cards(frame, [("archer_queen", 474), ("overgrowth_spell", 652)])
    for name, x in BATTLE:
        frames.put_state_card(frame, name, x)
    named = with_known_units(read_troop_bar(frame, layout), before)
    assert [(slot.unit, slot.state) for slot in named.slots] == [
        ("archer", SELECTED),
        ("pekka", EMPTY),
        ("wall_wrecker", DEPLOYED),
        ("barbarian_king", SPENT),
        ("archer_queen", READY),
        ("grand_warden", SPENT),
        ("overgrowth_spell", READY),
        ("rage_spell", EMPTY),
    ]


def test_the_selected_queen_is_named_only_by_her_scaled_up_picture(layout):
    frame = one_card("archer_queen_selected", 479)
    without = replace(
        layout, icons=tuple(icon for icon in layout.icons if icon.unit != "archer_queen")
    )
    (slot,) = read_troop_bar(frame, without).slots
    assert (slot.kind, slot.unit, slot.state) == (H, None, SELECTED)
    (slot,) = read_troop_bar(frame, layout).slots
    assert (slot.kind, slot.unit, slot.state) == (H, "archer_queen", SELECTED)
