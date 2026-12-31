"""The troop bar reader on real cards of the bar (tests/data/troop_bar) and damaged ones."""

from dataclasses import replace

import frames
import numpy as np
import pytest

from cocbot.errors import VisionError
from cocbot.geometry import Region
from cocbot.troop_bar import (
    COUNTED_KINDS,
    CardState,
    Slot,
    SlotKind,
    TroopBar,
    UnitIcon,
    confirm_bar,
    format_troop_bar,
    read_troop_bar,
)

T, P, S, H = SlotKind.TROOP, SlotKind.SPELL, SlotKind.SIEGE, SlotKind.HERO
# What the reader must say about the one army seen so far: kind, unit, count, x.
EXPECTED = [
    (T, "archer", 5, 118),
    (T, "pekka", 11, 203),
    (S, "wall_wrecker", None, 302),
    (H, "barbarian_king", None, 390),
    (H, "archer_queen", None, 474),
    (H, "grand_warden", None, 558),
    (P, "overgrowth_spell", 5, 652),
    (P, "rage_spell", 1, 745),
]
# The count strip of the layout, relative to a card.
STRIP = Region(26, 2, 49, 20)


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


def facts(bar: TroopBar | None) -> list[tuple]:
    assert bar is not None
    assert [slot.index for slot in bar.slots] == list(range(1, len(bar.slots) + 1))
    return [(slot.kind, slot.unit, slot.count, slot.rect.x) for slot in bar.slots]


def card(unit: str) -> np.ndarray:
    return frames.troop_card(unit).copy()


def hazy(image: np.ndarray, white: float) -> np.ndarray:
    """``image`` behind a white haze, as right after the clouds."""
    return np.clip(image * (1 - white) + 255 * white, 0, 255).astype(np.uint8)


def test_the_test_data_is_complete():
    files = sorted(path.stem for path in (frames.DATA_DIR / "troop_bar").glob("*.png"))
    assert files == sorted(unit for unit, _ in frames.ARMY)
    assert all(frames.troop_card(unit).shape == (103, 77, 3) for unit in files)


@pytest.mark.parametrize("battle", [False, True])
def test_the_whole_bar_is_read(layout, battle):
    bar = read_troop_bar(frames.bar_frame(1, battle=battle), layout)
    assert facts(bar) == EXPECTED
    assert bar.clean and bar.complete
    assert all(
        slot.rect == Region(x, 641, 77, 103)
        for slot, (*_, x) in zip(bar.slots, EXPECTED, strict=True)
    )
    assert all(slot.state is CardState.READY and slot.selected is False for slot in bar.slots)


def test_cards_are_found_wherever_the_army_puts_them(layout):
    cards = [("rage_spell", 131), ("archer_queen", 240), ("archer", 700), ("pekka", 1000)]
    bar = read_troop_bar(frames.bar_frame(2, cards), layout)
    assert facts(bar) == [
        (P, "rage_spell", 1, 131),
        (H, "archer_queen", None, 240),
        (T, "archer", 5, 700),
        (T, "pekka", 11, 1000),
    ]
    assert bar.complete


@pytest.mark.parametrize("seed", range(5))
def test_the_map_behind_the_bar_does_not_matter(layout, seed):
    frame = frames.put_cards(np.ascontiguousarray(frames.texture(seed)[:, ::-1]))
    assert facts(read_troop_bar(frame, layout)) == EXPECTED


def test_a_card_with_an_unknown_picture_keeps_its_kind_and_count(layout):
    stranger = card("archer")
    stranger[23:65] = stranger[23:65, ::-1]
    bar = read_troop_bar(frames.bar_frame(1, [(stranger, 400), ("pekka", 500)]), layout)
    (kind, unit, count, x), pekka = facts(bar)
    assert (kind, unit, count) == (T, None, 5)
    # Without its picture a card is placed by its rim, to a pixel or two.
    assert abs(x - 400) <= 1
    assert pekka == (T, "pekka", 11, 500)
    assert bar.complete and bar.slot("archer") is None and bar.slot("pekka") is bar.slots[1]


def test_a_card_with_an_unknown_rim_colour_has_no_kind_and_no_count(layout):
    stranger = np.ascontiguousarray(card("archer")[:, :, ::-1])
    bar = read_troop_bar(frames.bar_frame(1, [(stranger, 400), ("pekka", 500)]), layout)
    assert facts(bar)[0][:3] == (None, None, None)
    assert bar.clean and not bar.complete


def test_a_rim_that_fits_two_kinds_is_no_kind(layout):
    twins = replace(layout, rim_colors={**layout.rim_colors, H: layout.rim_colors[P]})
    bar = read_troop_bar(frames.bar_frame(1), twins)
    assert [slot.kind for slot in bar.slots] == [T, T, S, None, None, None, None, None]


def test_a_darker_or_lighter_frame_is_no_kind_rather_than_another_one(layout):
    # The middle rim row of a hero card is that of a spell card at 78 % of its brightness.
    frame = frames.bar_frame(1, battle=True).astype(np.float32)
    for percent in range(50, 151):
        bar = read_troop_bar(np.clip(frame * percent / 100, 0, 255).astype(np.uint8), layout)
        if bar is None:
            continue
        by_x = {x: (kind, unit, count) for kind, unit, count, x in EXPECTED}
        for slot in bar.slots:
            kind, unit, count = by_x[min(by_x, key=lambda x: abs(x - slot.rect.x))]
            assert slot.kind in (kind, None), percent
            assert slot.unit in (unit, None), percent
            assert slot.count in (count, None), percent
        if percent in (75, 76, 78, 80, 130):
            assert all(slot.kind is None for slot in bar.slots) and not bar.complete
        assert not bar.complete or facts(bar) == EXPECTED
    assert read_troop_bar(frame.astype(np.uint8), layout).complete


@pytest.mark.parametrize(("unit", "gain"), [("rage_spell", 0.78), ("archer_queen", 1.3)])
def test_a_dimmed_spell_is_no_hero_and_a_bright_hero_no_spell(layout, unit, gain):
    changed = np.clip(card(unit) * gain, 0, 255).astype(np.uint8)
    bar = read_troop_bar(frames.bar_frame(1, [(changed, 300)]), layout)
    assert [found[:3] for found in facts(bar)] == [(None, None, None)]
    assert bar.clean and not bar.complete


@pytest.mark.parametrize("row", [98, 99, 100])
def test_every_rim_row_must_have_the_colour_of_the_kind(layout, row):
    def kind(off: int) -> SlotKind | None:
        changed = card("archer")
        changed[row, :, 0] -= off  # blue is the lightest channel of this rim, 141 at least
        return read_troop_bar(frames.bar_frame(1, [(changed, 300)]), layout).slots[0].kind

    assert layout.kind_tolerance == 10
    assert (kind(0), kind(8), kind(14)) == (T, T, None)


def test_a_picture_on_a_card_of_another_kind_is_no_unit(layout):
    # An archer picture in a spell card: the count is still that of a spell card.
    mixed = card("rage_spell")
    mixed[23:65, 8:70] = card("archer")[23:65, 8:70]
    assert facts(read_troop_bar(frames.bar_frame(1, [(mixed, 300)]), layout))[0][:3] == (
        P,
        None,
        1,
    )


def test_a_dimmed_picture_is_no_unit(layout):
    # Correlation alone would still take the darkened picture for the archer.
    dim = card("archer")
    dim[23:65] = (dim[23:65] * 0.6).astype(np.uint8)
    assert facts(read_troop_bar(frames.bar_frame(1, [(dim, 300)]), layout)) == [(T, None, 5, 300)]


def test_a_faint_rim_is_no_card(layout):
    # Light enough and dark enough, but without the contrast of a rim over its outline.
    faint = card("archer")
    faint[98:101] = np.minimum(faint[98:101], 120)
    faint[101:103, 6:60] = 75
    assert read_troop_bar(frames.bar_frame(1, [(faint, 300)]), layout) is None
    faint[101:103, 6:60] = 45
    assert facts(read_troop_bar(frames.bar_frame(1, [(faint, 300)]), layout))[0][3] == 300


def test_the_rim_is_light_on_three_rows_over_a_dark_outline(layout):
    def found(change) -> bool:
        changed = card("archer")  # rows 98..100: the rim, 101 and 102: the outline
        change(changed)
        return read_troop_bar(frames.bar_frame(1, [(changed, 300)]), layout) is not None

    def grey(level: int):
        def change(image: np.ndarray) -> None:
            image[98:103] = 20
            image[98:101, 6:62] = level

        return change

    assert found(grey(112)) and not found(grey(105))
    # The first rim row may be a highlight, but not dark.
    assert found(lambda image: image[98].fill(112))
    assert not found(lambda image: image[98].fill(105))
    # The first outline row is well below the rim, not a fourth row of it.
    assert found(lambda image: image[101].fill(90))
    assert not found(lambda image: image[101].fill(115))


def test_two_matching_pictures_are_no_unit(layout):
    archer = next(icon for icon in layout.icons if icon.unit == "archer")
    twin = UnitIcon("twin", archer.kind, archer.template, archer.offset)
    doubled = replace(layout, icons=(*layout.icons, twin))
    bar = read_troop_bar(frames.bar_frame(1), doubled)
    assert facts(bar)[0][:3] == (T, None, 5)
    assert facts(bar)[1:] == EXPECTED[1:]


def test_only_troops_and_spells_have_a_count(layout):
    assert COUNTED_KINDS == {T, P}
    siege = card("wall_wrecker")
    header = card("archer")[STRIP.y : STRIP.y + STRIP.h, STRIP.x : STRIP.x + STRIP.w]
    siege[STRIP.y : STRIP.y + STRIP.h, STRIP.x : STRIP.x + STRIP.w] = header
    bar = read_troop_bar(frames.bar_frame(1, [(siege, 300)]), layout)
    assert (bar.slots[0].kind, bar.slots[0].count, bar.slots[0].counted) == (S, None, False)
    assert bar.complete


def test_a_count_without_its_sign_is_not_read(layout):
    damaged = card("pekka")
    # The "x" of "x11" (strip columns 20..30) painted over with the header colour.
    damaged[4:20, 44:58] = damaged[4:20, 30:31]
    bar = read_troop_bar(frames.bar_frame(1, [(damaged, 300)]), layout)
    assert facts(bar) == [(T, "pekka", None, 300)]
    assert bar.clean and not bar.complete


def test_a_count_without_its_last_digit_is_not_read(layout):
    damaged = card("pekka")
    # The last 1 of "x11" (strip columns 39..43) painted over with the header colour.
    damaged[2:22, 64:76] = damaged[2:22, 30:31]
    frame = frames.bar_frame(1, [(damaged, 300)])
    assert facts(read_troop_bar(frame, layout)) == [(T, "pekka", None, 300)]
    assert layout.count_right_slack == 7
    # The slack of the village counters would take the rest for the count.
    loose = replace(layout, count_right_slack=12)
    assert facts(read_troop_bar(frame, loose)) == [(T, "pekka", 1, 300)]


def test_a_haze_over_a_card_is_no_kind_rather_than_a_wrong_one(layout):
    light = [(hazy(frames.troop_card(unit), 0.12), x) for unit, x in frames.ARMY]
    bar = read_troop_bar(frames.bar_frame(1, light), layout)
    assert len(bar.slots) == 8
    assert all(
        abs(slot.rect.x - x) <= 1 for slot, (_, x) in zip(bar.slots, frames.ARMY, strict=True)
    )
    assert all(slot.kind is None and slot.count is None for slot in bar.slots)
    assert not bar.complete
    # A thick haze hides the rims: nothing is a card any more.
    thick = [(hazy(frames.troop_card(unit), 0.5), x) for unit, x in frames.ARMY]
    assert read_troop_bar(frames.bar_frame(1, thick), layout) is None


@pytest.mark.parametrize(
    "frame",
    [
        frames.village_frame(1),
        frames.enemy_frame(1),
        frames.clouds_frame(1),
        frames.army_window_frame(1),
        np.zeros((750, 1200, 3), np.uint8),
        np.full((750, 1200, 3), 255, np.uint8),
    ],
    ids=["village", "enemy_without_bar", "clouds", "army_window", "black", "white"],
)
def test_a_frame_without_cards_is_no_troop_bar(layout, frame):
    assert read_troop_bar(frame, layout) is None


@pytest.mark.parametrize("shift", [-6, -3, 3, 6])
def test_a_bar_at_another_height_is_not_read(layout, shift):
    frame = frames.enemy_frame(1)
    for unit, x in frames.ARMY:
        frames.put(frame, frames.troop_card(unit), frames.Point(x, frames.CARD_TOP + shift))
    assert read_troop_bar(frame, layout) is None


def test_a_cut_off_card_makes_the_read_unclear(layout):
    # The right part of the first card is covered: its rim is too short for a card.
    frame = frames.bar_frame(1)
    frame[600:750, 150:200] = (30, 30, 30)
    bar = read_troop_bar(frame, layout)
    assert facts(bar) == EXPECTED[1:]
    assert not bar.clean and not bar.complete
    assert format_troop_bar(bar)[-1].startswith("unclear:")
    # Alone it is no bar at all.
    frame = frames.bar_frame(1, [("archer", 118)])
    frame[600:750, 150:200] = (30, 30, 30)
    assert read_troop_bar(frame, layout) is None


def test_known_limit_a_card_without_its_rim_is_missing_without_a_trace(layout):
    # Nothing tells this bar from a bar of seven cards: the read is clean and complete,
    # and the P.E.K.K.A card is "slot 1". Callers go by unit and x, never by the index.
    frame = frames.bar_frame(1)
    frame[739:744, 118:195] = (30, 30, 30)
    bar = read_troop_bar(frame, layout)
    assert facts(bar) == EXPECTED[1:]
    assert bar.clean and bar.complete
    assert (bar.slot("pekka").index, bar.slot("pekka").rect.x) == (1, 203)


def test_a_card_that_leaves_the_band_is_not_a_slot(layout):
    assert layout.band == Region(100, 641, 1000, 103)
    bar = read_troop_bar(frames.bar_frame(1, [("archer", 300), ("pekka", 1030)]), layout)
    assert facts(bar) == [(T, "archer", 5, 300)]
    assert not bar.clean
    bar = read_troop_bar(frames.bar_frame(1, [("archer", 97), ("pekka", 300)]), layout)
    assert facts(bar) == [(T, "pekka", 11, 300)]
    assert not bar.clean
    # A card that ends exactly at an edge of the band is one, a pixel further it is not
    # (the rim of the archer card starts exactly 6 pixels in).
    bar = read_troop_bar(frames.bar_frame(1, [("archer", 100), ("archer", 1023)]), layout)
    assert [slot.rect.x for slot in bar.slots] == [100, 1023] and bar.clean
    for x in (99, 1024):
        bar = read_troop_bar(frames.bar_frame(1, [("archer", x), ("pekka", 300)]), layout)
        assert facts(bar) == [(T, "pekka", 11, 300)] and not bar.clean


def test_a_rim_without_the_hint_is_still_a_card_and_a_longer_one_is_not(layout):
    assert layout.rim_length == (48, 68)
    plain = card("archer")
    plain[98:103, 50:71] = plain[98:103, 29:50]
    assert facts(read_troop_bar(frames.bar_frame(1, [(plain, 300)]), layout)) == [
        (T, "archer", 5, 300)
    ]
    # A rim that goes on beyond the width of a card is not one.
    frame = frames.bar_frame(1, [(plain, 300)])
    frame[739:744, 370:380] = frame[739:744, 360:370]
    assert read_troop_bar(frame, layout) is None


def test_cards_closer_than_a_card_width_are_unclear(layout):
    frame = frames.bar_frame(1, [("archer", 300)])
    frames.put(frame, frames.troop_card("pekka"), frames.Point(360, frames.CARD_TOP))
    bar = read_troop_bar(frame, layout)
    assert len(bar.slots) == 1
    assert not bar.clean


@pytest.mark.parametrize(
    "frame",
    [
        np.zeros((750, 1200), np.uint8),
        np.zeros((750, 1200, 4), np.uint8),
        np.zeros((750, 1200, 3), np.float32),
        np.zeros((720, 1280, 3), np.uint8),
        np.zeros((750, 1199, 3), np.uint8),
        None,
    ],
)
def test_a_frame_of_the_wrong_type_or_size_is_a_vision_error(layout, frame):
    with pytest.raises(VisionError):
        read_troop_bar(frame, layout)


def test_the_shipped_pictures_avoid_everything_that_moves(layout):
    dragons = [("balloon", T), ("dragon", T), ("baby_dragon", T), ("minion_prince", H)]
    dragons += [("lightning_spell", P), ("earthquake_spell", P), ("stone_slammer", S)]
    dragons += [("battle_blimp", S), ("flame_flinger", S), ("siege_barracks", S)]
    dragons += [("clan_banner", S), ("electro_dragon", T), ("dragon_duke", H)]
    dragons += [("royal_champion", H), ("freeze_spell", P), ("invisibility_spell", P)]
    dragons += [("dragon_rider", T), ("totem_spell", P), ("cardboard_pekka", T)]
    assert [(icon.unit, icon.kind) for icon in layout.icons] == [
        (unit, kind) for kind, unit, _, _ in EXPECTED
    ] + dragons
    for icon in layout.icons:
        height, width = icon.template.image.shape[:2]
        # Below the header with the count (card rows 2..21), above the level badge and
        # the buttons (from row 70), left of the edge the keyboard hint overhangs.
        assert icon.offset.y >= 23 and icon.offset.y + height <= 65
        assert icon.offset.x >= 6 and icon.offset.x + width <= 72
    # The "!" of a siege card bobs over the middle of its picture.
    sieges = [icon for icon in layout.icons if icon.kind is S]
    assert len(sieges) == 6 and all(icon.offset.x >= 48 for icon in sieges)


def test_the_bar_of_the_dragon_riders(layout):
    """Live 26.12.: every card has its name."""
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[600:] = frames.data("troop_bar/live/riders_bar.png")
    bar = read_troop_bar(frame, layout)
    heroes = ["minion_prince", "dragon_duke", "grand_warden", "royal_champion"]
    assert bar.clean and [(slot.unit, slot.count) for slot in bar.slots] == [
        ("dragon", 7),
        ("dragon_rider", 8),
        ("stone_slammer", None),
        *[(hero, None) for hero in heroes],
        ("totem_spell", 5),
        ("rage_spell", 2),
        ("freeze_spell", 2),
    ]


# --- two reads, printing ----------------------------------------------------------------


def bar_of(*slots: tuple, clean: bool = True) -> TroopBar:
    return TroopBar(
        tuple(
            Slot(index, Region(x, 641, 77, 103), kind, unit, count)
            for index, (kind, unit, count, x) in enumerate(slots, 1)
        ),
        clean,
    )


def test_confirm_keeps_what_two_reads_agree_on():
    first = bar_of((T, "archer", 5, 118), (T, "pekka", 11, 203), (H, "archer_queen", None, 474))
    assert confirm_bar(first, first) == first
    second = bar_of((T, "archer", 4, 119), (None, None, None, 201), (H, None, None, 474))
    assert confirm_bar(first, second) == bar_of(
        (T, "archer", None, 119), (None, None, None, 201), (H, None, None, 474)
    )
    # What only the second read knows is not confirmed either.
    third = bar_of((None, None, 5, 118), (P, "rage_spell", 11, 203), (H, None, None, 474))
    assert confirm_bar(third, first) == bar_of(
        (None, None, 5, 118), (None, None, 11, 203), (H, None, None, 474)
    )
    ready = replace(first, slots=tuple(replace(s, state=CardState.READY) for s in first.slots))
    selected = replace(
        ready, slots=(replace(ready.slots[0], state=CardState.SELECTED), *ready.slots[1:])
    )
    assert confirm_bar(ready, selected).slots[0].state is None
    assert confirm_bar(ready, selected).slots[0].selected is None
    assert confirm_bar(ready, selected).slots[1].selected is False
    assert confirm_bar(selected, selected).slots[0].selected is True


def test_confirm_refuses_reads_that_show_different_bars():
    first = bar_of((T, "archer", 5, 118), (T, "pekka", 11, 203))
    assert confirm_bar(None, first) is None
    assert confirm_bar(first, None) is None
    assert confirm_bar(first, bar_of((T, "archer", 5, 118))) is None
    assert confirm_bar(first, bar_of((T, "archer", 5, 118), (T, "pekka", 11, 206))) is None
    assert confirm_bar(first, bar_of((T, "archer", 5, 118), (T, "pekka", 11, 205))) is not None
    unclear = replace(first, clean=False)
    assert confirm_bar(first, unclear) is None
    assert confirm_bar(unclear, first) is None


def test_complete_and_slot():
    bar = bar_of((T, "archer", 5, 118), (H, "archer_queen", None, 474), (T, "archer", 2, 600))
    assert bar.complete
    assert bar.slot("archer_queen") is bar.slots[1]
    # Two cards of one unit: the reader does not pick one.
    assert bar.slot("archer") is None and bar.slot("pekka") is None
    assert not bar_of((T, "archer", None, 118)).complete
    assert not bar_of((None, None, None, 118)).complete
    assert not bar_of((T, "archer", 5, 118), clean=False).complete
    assert bar_of((P, None, 0, 118)).complete


def test_the_printed_form():
    assert format_troop_bar(None) == ["no troop bar"]
    bar = bar_of((T, "archer", 5, 118), (P, None, None, 203), (H, "archer_queen", None, 474))
    bar = replace(bar, slots=(*bar.slots, Slot(4, Region(600, 641, 77, 103), None, None, None)))
    bar = replace(
        bar,
        slots=(
            replace(bar.slots[0], state=CardState.SELECTED),
            replace(bar.slots[1], state=CardState.EMPTY),
            replace(bar.slots[2], state=CardState.DEPLOYED),
            bar.slots[3],
        ),
    )
    assert format_troop_bar(bar) == [
        "slot 1: troop archer x5 state=selected at 118,641",
        "slot 2: spell unknown x? state=empty at 203,641",
        "slot 3: hero archer_queen state=deployed at 474,641",
        "slot 4: unknown unknown state=unknown at 600,641",
    ]
    assert format_troop_bar(replace(bar_of((S, "wall_wrecker", None, 302)), clean=False)) == [
        "slot 1: siege wall_wrecker state=unknown at 302,641",
        "unclear: something card-like is no card of the known shape",
    ]
