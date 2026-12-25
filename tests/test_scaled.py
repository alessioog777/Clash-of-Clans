"""Pictures that were scaled to the reference size (crops of a game started at 1680x1050 with
its window at 1446x904, 1294x809 and 1370x856): their texts are a few percent wider."""

import cv2
import frames
import numpy as np
import pytest

from cocbot import scaled
from cocbot.geometry import Point
from cocbot.loot import read_loot
from cocbot.state import Screen
from cocbot.upgrade_menu_layout import SEPARATOR_SHARE, SEPARATOR_X
from cocbot.upgrade_menu_rows import _dark_share
from cocbot.upgrade_menu_vision import read_page
from cocbot.village import read_resources
from cocbot.vision import anchor_score

SIZES = ("1446", "1294")
PLACES = {
    "menu_top": Point(826, 3),
    "menu_tab": Point(830, 660),
    "end_battle": Point(14, 568),
    "next": Point(1016, 532),
    "loot": Point(28, 74),
    "home": Point(515, 605),
    "hud": Point(1026, 18),
    "menu_rows": Point(808, 272),
    "menu_row9": Point(808, 534),
    "attack_swords": Point(6, 26),
    "attack_coin": Point(182, 521),
}


def shown(size: str, *names: str) -> np.ndarray:
    frame = np.zeros((750, 1200, 3), np.uint8)
    for name in names:
        frames.put(frame, frames.data(f"scaled/{name}_{size}.png"), PLACES[name])
    return frame


def stretched(picture: np.ndarray, factor: float) -> np.ndarray:
    size = (round(picture.shape[1] * factor), round(picture.shape[0] * factor))
    return cv2.resize(picture, size, interpolation=cv2.INTER_CUBIC)


SCREENS = (
    (("menu_top", "menu_tab"), Screen.BUILDER_MENU),
    (("end_battle", "next"), Screen.SCOUT),
    (("home",), Screen.BATTLE_RESULT),
)
ATTACK = (("attack_swords", "attack_coin"), Screen.ATTACK_MENU)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("names, screen", SCREENS)
def test_a_screen_with_other_letters_is_recognised(size, names, screen):
    with scaled.reading_scaled():
        assert frames.shipped_classifier().classify(shown(size, *names)).screen is screen


@pytest.mark.parametrize("size", SIZES)
def test_without_the_flag_end_battle_is_refused_as_before(size):
    frame = shown(size, "end_battle", "next")
    assert frames.shipped_classifier().classify(frame).screen is Screen.UNKNOWN


@pytest.mark.parametrize("names, screen", (*SCREENS, ATTACK))
@pytest.mark.parametrize("dim", (0.88, 0.85, 0.75, 0.5))
def test_a_dimmed_screen_is_still_no_screen(names, screen, dim):
    frame = (shown("1446", *names) * dim).astype(np.uint8)
    with scaled.reading_scaled():
        assert frames.shipped_classifier().classify(frame).screen is not screen


@pytest.mark.parametrize("names, screen", (*SCREENS, ATTACK))
@pytest.mark.parametrize("light", (1.0, 0.95))
def test_a_picture_a_little_darker_is_still_recognised(names, screen, light):
    frame = (shown("1446", *names) * light).astype(np.uint8)
    with scaled.reading_scaled():
        assert frames.shipped_classifier().classify(frame).screen is screen


@pytest.mark.parametrize("names, screen", (SCREENS[0], ATTACK))
@pytest.mark.parametrize("colour", (0.0, 0.5))
def test_a_grey_control_is_no_lit_one(names, screen, colour):
    frame = shown("1446", *names)
    grey = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    with scaled.reading_scaled():
        mixed = cv2.addWeighted(frame, colour, grey, 1 - colour, 0)
        assert frames.shipped_classifier().classify(mixed).screen is not screen


@pytest.mark.parametrize("size", SIZES)
def test_every_number_is_read(size):
    with scaled.reading_scaled():
        resources = read_resources(shown(size, "hud"), frames.shipped_layout().counters)
        loot = read_loot(shown(size, "loot"), frames.shipped_scout_layout().loot)
    assert dict(resources.items()) == {
        "gold": 6103149,
        "elixir": 4193988,
        "dark_elixir": 274391,
        "gems": 9354,
    }
    assert (loot.gold, loot.elixir, loot.dark_elixir) == (513771, 625648, 1219)


def test_the_rows_of_the_builder_menu_are_read():
    with scaled.reading_scaled():
        page = read_page(shown("1446", "menu_top", "menu_rows", "menu_tab"))
    rows = {row.name_id: (row.price, row.badge) for row in page.rows if not row.partial}
    assert rows["minion_prince"] == (160000, None)
    assert rows["squad_barracks"] == (3000000, 2)
    assert set(rows) == {"suggested", "minion_prince", "squad_barracks"}


def list_rows(*light: int) -> np.ndarray:
    """A frame whose rows from 300 on are as light as ``light``, the others 110."""
    frame = np.full((750, 1200, 3), 110, np.uint8)
    for n, value in enumerate(light):
        frame[300 + n] = value
    return frame


@pytest.mark.parametrize(
    "light, borders",
    [
        ((66,), [300]),
        ((76,), [300]),  # a border between two rows of pixels
        ((110, 84, 76, 90), [302]),
        ((90,), []),
        ((72,) * 6, []),  # the empty part of the bar of an upgrade in progress
        ((76, 74, 72, 72, 73, 76), []),
    ],
)
def test_a_border_is_a_dark_line_and_a_bar_is_none(light, borders):
    with scaled.reading_scaled():
        dark = _dark_share(list_rows(*light), SEPARATOR_X)
    assert np.nonzero(dark >= SEPARATOR_SHARE)[0].tolist() == borders


def test_a_level_that_only_shifted_copies_read_is_not_believed():
    """The badge shows a 9; two copies 0.4 px beside it were read as a 3."""
    frame = shown("1446", "menu_top", "menu_tab")
    frames.put(frame, frames.data("scaled/menu_row9_1370.png"), PLACES["menu_row9"])
    with scaled.reading_scaled():
        rows = [row for row in read_page(frame).rows if row.price]
    assert [row.price for row in rows] == [120000]
    assert rows[0].badge in (None, 9)


def test_with_exact_pictures_nothing_changes():
    text = frames.template("attack/end_battle_en.png")
    area = frames.data("scaled/end_battle_1446.png")
    assert not scaled.active()
    assert scaled.fitted(area, text) is text
    assert scaled.match(area, text)[3] is None
    assert scaled.allowed(20.0) == 20.0
    assert scaled.slack(300) == 0
    asked = []
    read = scaled.agreed(lambda strip: asked.append(strip) or 7)
    assert read(area) == 7
    assert len(asked) == 1 and asked[0] is area


@pytest.mark.parametrize("factor", (0.95, 0.96, 0.97, 1.0, 1.03, 1.05))
def test_every_text_anchor_is_found_in_other_sizes(factor):
    """A simulation: the templates themselves, stretched."""
    missed = []
    with scaled.reading_scaled():
        for definition in frames.shipped_classifier()._definitions:
            for anchor in definition.anchors:
                if anchor.template is None or not scaled.is_text(anchor.template.image):
                    continue
                picture = stretched(anchor.template.image, factor)
                height, width = picture.shape[:2]
                frame = np.full((750, 1200, 3), picture[0, 0], np.uint8)
                region = anchor.region
                at = Point(
                    region.x + max((region.w - width) // 2, 0),
                    region.y + max((region.h - height) // 2, 0),
                )
                frames.put(frame, picture, at)
                if anchor_score(frame, anchor) < anchor.threshold:
                    missed.append((definition.screen.value, anchor.name))
    assert not missed


def test_a_number_two_copies_disagree_about_is_not_read():
    values = iter((5, 5, 6))
    with scaled.reading_scaled():
        assert scaled.agreed(lambda strip: next(values, None))(np.zeros((9, 9), np.uint8)) is None
        assert scaled.agreed(lambda strip: 5)(np.zeros((9, 9), np.uint8)) == 5


def test_the_picture_itself_must_show_a_tiny_number():
    values = iter((None, 3, 3, 3))
    with scaled.reading_scaled():
        assert scaled.steady(lambda strip: next(values))(np.zeros((9, 9), np.uint8)) is None


@pytest.mark.parametrize(
    "change, reserve",
    [((1, 1, 1), True), ((0.95, 0.95, 0.95), True), ((0.9, 0.9, 0.9), False), ((1, 1, 0.9), False)],
)
def test_the_reserve_is_only_for_what_is_lit_in_every_colour(change, reserve):
    icon = np.full((20, 20, 3), 200, np.uint8)
    icon[::2] = 100
    seen = cv2.GaussianBlur(icon, (3, 3), 0) * np.array(change)
    seen = seen.astype(np.uint8)
    assert scaled.difference(seen, icon, lit=True) == scaled.difference(seen, icon)
    with scaled.reading_scaled():
        lit, plain = scaled.difference(seen, icon, lit=True), scaled.difference(seen, icon)
    assert (lit < plain) is reserve
