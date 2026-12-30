"""A small 16:9 screen (1366x768 and the like) draws everything softer. Each picture is made
smaller in four ways, because nobody knows how soft the game draws it, and has to be read as
the large one."""

from dataclasses import replace
from types import SimpleNamespace

import cv2
import pytest
from fakes import FakeClock
from frames import shipped_troop_bar_layout
from wide_game import SMALL, WideGame, wide_picture

from cocbot import scaled
from cocbot import upgrade_menu_screens as screens
from cocbot.attack_battle import Battle
from cocbot.attack_zoom import PlanStopped
from cocbot.geometry import Region, Size
from cocbot.troop_bar import CardState, SlotKind, read_troop_bar
from cocbot.troop_cards import FoundCard, prefer_named

SIZES = [SMALL, Size(1280, 720), Size(1366, 768), Size(1440, 810), Size(1520, 855)]
WAYS = {
    "linear": cv2.INTER_LINEAR,
    "area": cv2.INTER_AREA,
    "cubic": cv2.INTER_CUBIC,
    "lanczos": cv2.INTER_LANCZOS4,
}
small = pytest.mark.parametrize("size", SIZES, ids=str)
ways = pytest.mark.parametrize("way", WAYS.values(), ids=WAYS)


@pytest.fixture
def look(window_config):
    def look(name, *size_and_way):
        return WideGame(window_config, wide_picture(name, *size_and_way)).device.screenshot()

    return look


def cards(frame):
    bar = read_troop_bar(frame, shipped_troop_bar_layout())
    return bar, [(slot.unit, slot.kind, slot.count, slot.state) for slot in bar.slots]


@small
@ways
def test_every_card_before_an_attack_is_known(look, size, way):
    bar, seen = cards(look("scout1", size, way))
    assert bar.complete and seen == cards(look("scout1"))[1]
    assert ("stone_slammer", SlotKind.SIEGE) in [card[:2] for card in seen]


@small
@ways
def test_a_hero_that_was_sent_is_never_called_ready(look, size, way):
    """A card that looks unused would be played again."""
    bar, _ = cards(look("run_05", size, way))
    assert bar.clean
    heroes = [slot.state.value for slot in bar.slots if slot.kind is SlotKind.HERO and slot.state]
    assert heroes.count("deployed") == 3 and "ready" not in heroes


def test_the_soft_edge_of_a_deployed_card_is_no_second_card():
    def card(x, state):
        return FoundCard(Region(x, 641, 77, 103), state, SlotKind.HERO, None, None)

    sent, edge = card(400, CardState.DEPLOYED), card(408, CardState.READY)
    assert prefer_named([edge], [sent]) == [edge, sent]  # 16:10, as ever
    with scaled.reading_wide():
        assert prefer_named([edge], [sent]) == [sent]


@pytest.mark.parametrize("size", [*SIZES, Size(1613, 907)], ids=str)
@ways
def test_the_builder_whose_tap_opens_the_menu_is_found(look, monkeypatch, size, way):
    # Not by a hair: the picture of a real screen is never quite like these.
    monkeypatch.setattr(screens, "WIDE_FACE_MIN_SCORE", screens.WIDE_FACE_MIN_SCORE + 0.03)
    match = screens.builder_face(look("back", size, way))
    assert match is not None
    assert abs(match.x - 1100) <= 2 and abs(match.y - 585) <= 2


@pytest.mark.parametrize("name", ["attack_menu", "scout1", "night_boat", "army", "clouds"])
@pytest.mark.parametrize("size", [SMALL, Size(1613, 907)], ids=str)
def test_the_builder_is_not_found_elsewhere(look, name, size):
    assert screens.builder_face(look(name, size)) is None


# -- a card whose kind nobody can tell -------------------------------------------------------------


def reference(frame):
    """The bar the battle starts with, when the siege machine has no name and no kind."""
    bar = read_troop_bar(frame, shipped_troop_bar_layout())
    slots = tuple(
        replace(slot, unit=None, kind=None) if slot.unit == "stone_slammer" else slot
        for slot in bar.slots
    )
    odd = replace(bar, slots=slots)
    assert odd.countable and not odd.complete
    clock = FakeClock()
    battle = SimpleNamespace(
        _clock=clock, _sleep=clock.sleep, _sight=lambda: SimpleNamespace(bar=odd),
        _timing=SimpleNamespace(poll_interval_s=0.5),
        _dump_bar=lambda _unit: None,
    )  # fmt: skip
    return Battle._reference(battle)


def test_an_attack_begins_without_a_card_of_an_unknown_kind(look):
    frame = look("scout1")
    bar = reference(frame)
    assert scaled.wide() and len(bar.slots) == 9
    scaled.set_wide(False)
    with pytest.raises(PlanStopped, match="could not be read"):
        reference(frame)
