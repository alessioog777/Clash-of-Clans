"""The Battle Blimp on the siege card and in the window "Change Troops", in real pictures.

tests/data/troop_bar/live, all of 2026-12-30, the donated Blimp of level 6 with an empty clan
castle ("!" on the card): the bar of a battle that starts with it (blimp_bar.png, the frame from
x 100, y 630), the selected siege card as Blimp and as Stone Slammer (86x140, like the cards in
../states) and the window with five machines (change_troops_five.png, from x 215, y 455).
Of 2026-12-31 the window with the castle's banner and five machines, which opened a part of a
pixel lower (change_troops_six.png, from x 205, y 455), and the bar of a battle that starts with
the army's own Flame Flinger (flinger_bar.png, cut like blimp_bar.png).
"""

import battle_frames
import cv2
import frames
import pytest
from attack_rig import put_counters
from attack_tap_rig import SIZE, Recorder, enemy, tapper_for
from siege_rig import FIVE, OTHER, window_of
from test_attack_siege import live_bar as banner_bar

from cocbot import scaled, wide_layouts
from cocbot.attack_layout import SIEGE_OUTSIDE
from cocbot.geometry import Point, Region, Size
from cocbot.siege_look import (
    BANNER,
    BARRACKS,
    BLIMP,
    CHOICE_MAX_DIFF,
    CHOICES,
    FLINGER,
    OUTSIDE,
    SLAMMER,
    find_arrows,
    find_choices,
    load_siege_looks,
    siege_card,
)
from cocbot.troop_bar import CardState, SlotKind, read_troop_bar
from cocbot.vision import TEMPLATES_DIR, difference, match_in_region
from cocbot.wide_view import View

READY, SELECTED = CardState.READY, CardState.SELECTED
SIEGE_X = 223
WINDOW_AT = Point(215, 455)
WAYS = [cv2.INTER_LINEAR, cv2.INTER_AREA, cv2.INTER_CUBIC, cv2.INTER_LANCZOS4]


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.fixture(scope="module")
def looks():
    return load_siege_looks(TEMPLATES_DIR)


def live_bar(card: str | None = None, name: str = "blimp"):
    """The bar of 30.12. (or ``name``); ``card``: the selected siege card in its place."""
    frame = enemy().copy()
    frames.put(frame, frames.data(f"troop_bar/live/{name}_bar.png"), Point(100, 630))
    if card is not None:
        frames.put_state_card(frame, frames.data(f"troop_bar/live/{card}.png"), SIEGE_X)
    return frame


def open_window(offer: tuple[str, ...] = ()):
    """The live window over a village, dimmed as in the game."""
    frame = battle_frames.dimmed(put_counters(enemy().copy()))
    frames.put(frame, window_of(offer) if offer else frames.data(FIVE), WINDOW_AT)
    return frame


@pytest.mark.parametrize(("name", "unit"), [("blimp", BLIMP), ("flinger", FLINGER)])
def test_the_bar_that_starts_with_another_machine_is_read_whole(layout, looks, name, unit):
    frame = live_bar(name=name)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.complete and siege_card(bar) == unit
    assert [(s.unit, s.count) for s in bar.slots] == [
        ("dragon", 17),
        (unit, None),
        ("minion_prince", None),
        ("dragon_duke", None),
        ("grand_warden", None),
        ("royal_champion", None),
        ("rage_spell", 5),
        ("freeze_spell", 1),
    ]
    assert all(slot.state is READY for slot in bar.slots)
    assert find_arrows(frame, bar.slots[1].rect, looks) == Point(276, 723)


@pytest.mark.parametrize(
    ("card", "unit"),
    [
        ("blimp_selected", BLIMP),
        ("slammer_empty_selected", SLAMMER),
        ("stone_slammer_swap_selected", SLAMMER),
        ("clan_banner_selected", BANNER),
    ],
)
def test_the_selected_card_is_named_and_has_the_green_button(layout, looks, card, unit):
    frame = live_bar(card)
    bar = read_troop_bar(frame, layout)
    slot = bar.slot(unit)
    assert siege_card(bar) == unit
    assert (slot.kind, slot.state, slot.rect.x) == (SlotKind.SIEGE, SELECTED, SIEGE_X)
    assert find_arrows(frame, slot.rect, looks) in (Point(275, 723), Point(276, 723))


@pytest.mark.parametrize("unit", [BLIMP, FLINGER, BARRACKS])
def test_no_other_card_looks_like_the_machine_and_it_like_no_other(layout, unit):
    """By far: half of what is asked for at most, on the cards of four real bars."""
    whole = {
        "blimp": live_bar(),
        "flinger": live_bar(name="flinger"),
        "blimp selected": live_bar("blimp_selected"),
        "slammer selected": live_bar("slammer_empty_selected"),
        "banner": banner_bar(),
    }
    for name in ("dragons_slammer_bar", "riders_bar"):
        picture = frames.data(f"troop_bar/live/{name}.png")
        whole[name] = enemy().copy()
        frames.put(whole[name], picture, Point(1200 - picture.shape[1] if name == "riders_bar"
                                               else 100, 750 - picture.shape[0]))  # fmt: skip
    seen = set()
    for name, frame in whole.items():
        for slot in read_troop_bar(frame, layout).slots:
            seen.add(slot.unit)
            for icon in layout.icons:
                if icon.unit == slot.unit or unit not in (icon.unit, slot.unit):
                    continue
                height, width = icon.template.image.shape[:2]
                x, y = slot.rect.x + icon.offset.x, slot.rect.y + icon.offset.y
                area = Region(x - 5, y - 5, width + 10, height + 10)
                match = match_in_region(frame, icon.template, area)
                assert match.score < 0.75, (name, slot.unit, icon.unit)
                assert difference(frame, icon.template, match) > 2 * layout.max_icon_diff
    assert {BLIMP, FLINGER, SLAMMER, BANNER, "balloon", "dragon", "dragon_rider"} <= seen


def test_the_window_offers_every_machine_of_the_army(layout, looks):
    choices = find_choices(open_window(), layout.icons, looks)
    assert set(choices) == {BLIMP, FLINGER, BARRACKS, SLAMMER}
    assert (choices[BLIMP], choices[SLAMMER]) == (Point(270, 542), Point(606, 541))
    # The donated Flame Flinger stands left of the one of the army.
    assert abs(choices[FLINGER].x - 354) <= 1 and abs(choices[BARRACKS].x - 522) <= 1
    assert find_choices(live_bar(), layout.icons, looks) is None


def test_the_window_that_opens_a_little_lower_is_known_too(layout, looks):
    """31.12.: it was not, stayed open, and the battle ended with every troop at home."""
    frame = battle_frames.dimmed(put_counters(enemy().copy()))
    frames.put(frame, frames.data("troop_bar/live/change_troops_six.png"), Point(205, 455))
    choices = find_choices(frame, layout.icons, looks)
    assert set(choices) == {BLIMP, FLINGER, BARRACKS, SLAMMER}
    assert abs(choices[BLIMP].x - 260) <= 3 and abs(choices[SLAMMER].x - 680) <= 3
    assert all(530 <= point.y <= 560 for point in choices.values())


def test_no_machine_of_the_window_is_taken_for_another(layout):
    frame = open_window()
    for number, unit in enumerate([BLIMP, FLINGER, FLINGER, BARRACKS, SLAMMER]):
        card = Region(228 + 84 * number, 495, 86, 108)
        for icon in layout.icons:
            if icon.kind is SlotKind.SIEGE and icon.unit != unit:
                match = match_in_region(frame, icon.template, card)
                assert match.score < 0.75
                assert difference(frame, icon.template, match) > 1.4 * CHOICE_MAX_DIFF


@pytest.mark.parametrize("unit", [BLIMP, SLAMMER])
def test_of_twins_the_first_is_taken(layout, looks, unit):
    choices = find_choices(open_window((OTHER, unit, OTHER, unit, unit)), layout.icons, looks)
    assert set(choices) == {unit, OTHER} and choices[unit].x in (354, 353)


@pytest.mark.parametrize("unit", [BLIMP, SLAMMER, OUTSIDE])
def test_a_machine_of_the_window_is_tapped_only_while_the_window_is_open(unit):
    window, closed = open_window(), live_bar("blimp_selected")
    device = Recorder(window)
    assert tapper_for(device, None).siege_pick(unit).sent and len(device.sent) == 1
    dark = battle_frames.dimmed(closed)
    for shots in ([closed], [window, closed], [dark] if unit != OUTSIDE else [dark, closed]):
        device = Recorder(*shots)
        assert not tapper_for(device, None).siege_pick(unit).sent and device.sent == []


def test_beside_the_window_is_tapped_on_any_dimmed_village():
    """So a window that is not known by its title can be closed, too."""
    device = Recorder(battle_frames.dimmed(live_bar("blimp_selected")))
    tapper = tapper_for(device, None)
    assert tapper.siege_pick(OUTSIDE).sent and tapper.taps[-1].point == SIEGE_OUTSIDE[SIZE]


def test_a_window_without_the_wanted_machine_can_still_be_closed():
    device = Recorder(open_window((OTHER, OTHER)))
    tapper = tapper_for(device, None)
    assert not tapper.siege_pick(SLAMMER).sent
    assert tapper.siege_pick(OUTSIDE).sent and tapper.taps[-1].point == SIEGE_OUTSIDE[SIZE]


@pytest.mark.parametrize("surface", [Size(1280, 720), Size(1613, 907), Size(1920, 1080)])
def test_at_16_9_the_tap_beside_the_window_is_on_the_counters_too(surface):
    """The window is drawn as the middle of the picture, the counters lie at its right edge."""
    battle = View(wide_layouts.BATTLE, surface)
    first, last = battle.target(Point(955, 18)), battle.target(Point(1155, 50))
    point = View(wide_layouts.WINDOW, surface).target(SIEGE_OUTSIDE[SIZE])
    assert first.x < point.x < last.x and first.y < point.y < last.y


# --- scaled pictures ----------------------------------------------------------------------


def soft(frame, height, way):
    """Drawn smaller or larger by the game, a picture is brought to 1200x750 again."""
    small = cv2.resize(frame, (round(height * 1.6), height), interpolation=way)
    return cv2.resize(small, (1200, 750), interpolation=cv2.INTER_LINEAR)


@pytest.mark.parametrize("wide", [False, True])
@pytest.mark.parametrize("height", [645, 700, 810, 893])
@pytest.mark.parametrize("way", WAYS)
def test_scaled_pictures_of_the_blimp_are_read_like_those_of_the_slammer(
    layout, looks, wide, height, way
):
    """These pictures are made here. Their soft rims hide the kind of many cards, and then the
    bot names none of them: the Blimp has to be named where the Slammer is, and nowhere else."""
    with scaled.reading_wide() if wide else scaled.reading_scaled():
        names = []
        for card, unit in (("blimp_selected", BLIMP), ("slammer_empty_selected", SLAMMER)):
            frame = soft(live_bar(card), height, way)
            slot = read_troop_bar(frame, layout).slots[1]
            assert slot.unit in (unit, None) and slot.state is SELECTED
            assert find_arrows(frame, slot.rect, looks) is not None
            names.append(slot.unit is not None)
        assert names[0] == names[1]
        bar = read_troop_bar(soft(live_bar(), height, way), layout)
        assert bar.slots[1].unit in ((BLIMP,) if wide else (BLIMP, None))
        choices = find_choices(soft(open_window(), height, way), layout.icons, looks)
        assert choices is not None and set(choices) == {BLIMP, FLINGER, BARRACKS, SLAMMER}
        for unit, x in ((BLIMP, 270), (SLAMMER, 606)):
            assert abs(choices[unit].x - x) <= 2 and abs(choices[unit].y - 541) <= 3


def test_the_card_is_nothing_without_exactly_one_known_machine(layout):
    bar = read_troop_bar(live_bar(), layout)
    assert siege_card(None) is None and siege_card(bar) in CHOICES
    twice = type(bar)((*bar.slots, bar.slot(BLIMP)))
    assert siege_card(twice) is None
