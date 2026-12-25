"""The dialogs of an upgrade and a research in a scaled picture: a simulation, the crops of the
other tests with the title drawn a part of a pixel beside its place and a little larger or
smaller, as the game does it at other sizes of its window (``cocbot.scaled``)."""

import cv2
import frames
import menu_rig
import numpy as np
import pytest
import research_game as rg
import upgrade_rig as rig
from test_upgrade_menu_refused import WINDOWS, window
from test_upgrade_menu_wall_title import BARE_ELIXIR, BARE_GOLD, bar_frame
from test_upgrade_wall_bar_en import DESELECT, TAP_VIEW, live_bar
from test_war_look import ENDED, map_frame

from cocbot import glyphs, scaled
from cocbot.geometry import Region
from cocbot.glyphs import read_fraction
from cocbot.night_rows import read_row
from cocbot.research_dialog import UPGRADE, UPGRADING, dialog_state, x_shown
from cocbot.research_layout import LAB_COUNTER, LAB_COUNTER_SCALE
from cocbot.troop_bar import CardState, read_troop_bar
from cocbot.upgrade_dialog import HERO_SPEC, MENU_SPEC, MENU_WALL_SPEC, check_dialog
from cocbot.upgrade_dialog_refused import refused_window, refused_x
from cocbot.upgrade_dialog_title import read_title
from cocbot.upgrade_layout import CONFIRM_AREA, DIALOG_X_POINT, TITLE_BAND
from cocbot.upgrade_menu_rows import row_boxes
from cocbot.upgrade_menu_vision import is_builder_menu
from cocbot.upgrade_menu_wall import read_wall_bar
from cocbot.upgrade_view import view_fit
from cocbot.war_look import war_look

SHIFTS = ((0.0, 0.4), (0.0, -0.4), (0.4, 0.4), (-0.3, 0.3), (0.0, 0.0))
FACTORS = (0.96, 1.0, 1.04)
KING = dict(resource="dark_elixir", name_id="barbarian_king", level=41, list_price=29_000)
TOWER = dict(resource="gold", name_id="archer_tower", level=15, list_price=650_000)
WALL = dict(resource="gold", name_id="wall", level=11, list_price=250_000)
DIALOGS = {
    "king": (HERO_SPEC, KING, dict(lower="dialog_lower_e05", title="title_e05")),
    "tower": (MENU_SPEC, TOWER, dict(lower="dialog_lower_e03", title="title_e03")),
    "wall": (MENU_WALL_SPEC, WALL, {}),
}


def moved(frame: np.ndarray, region, factor: float, shift: tuple[float, float]) -> None:
    """The content of ``region`` drawn ``factor`` times as large and ``shift`` further."""
    crop = region.crop(frame)
    x, y = (
        (n - 1) / 2 * (1 - factor) + by for n, by in zip((region.w, region.h), shift, strict=True)
    )
    crop[:] = cv2.warpAffine(
        crop.copy(),
        np.float32([[factor, 0, x], [0, factor, y]]),
        (region.w, region.h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def as_scaled(frame: np.ndarray, shift, factor: float = 1.0) -> np.ndarray:
    frame = frame.copy()
    moved(frame, TITLE_BAND, factor, shift)
    moved(frame, CONFIRM_AREA, 1.0, shift)  # icons do not vary in size, only texts do
    large = cv2.resize(frame, (1446, 904), interpolation=cv2.INTER_CUBIC)
    return cv2.resize(large, (1200, 750), interpolation=cv2.INTER_CUBIC)


def drawn(frame: np.ndarray, dx: float, dy: float, size=(1446, 904)) -> np.ndarray:
    """The whole ``frame`` drawn at ``size``, ``dx`` and ``dy`` beside its place, and scaled."""
    kx, ky = size[0] / 1200, size[1] / 750
    place = np.float32([[kx, 0, (kx - 1) / 2 + dx * kx], [0, ky, (ky - 1) / 2 + dy * ky]])
    large = cv2.warpAffine(
        frame, place, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )
    return cv2.resize(large, (1200, 750), interpolation=cv2.INTER_CUBIC)


@pytest.mark.parametrize("factor", FACTORS)
@pytest.mark.parametrize("shift", SHIFTS)
@pytest.mark.parametrize("name", DIALOGS)
def test_a_dialog_whose_title_lies_between_the_pixels_passes_and_only_for_its_row(
    name, shift, factor
):
    spec, row, parts = DIALOGS[name]
    frame = as_scaled(rig.dialog(**parts), shift, factor)
    with scaled.reading_scaled():
        assert read_title(frame).level == row["level"]
        verdict = check_dialog(frame, spec, storage=10**7, **row)
        assert (verdict.ok, verdict.reason, verdict.price) == (True, "", row["list_price"])
        for wrong in (
            dict(level=row["level"] - 1),
            dict(level=row["level"] + 1),
            dict(list_price=row["list_price"] + 1_000),
            dict(name_id="grand_warden" if name == "king" else "cannon"),
        ):
            if name == "wall" and "name_id" in wrong:
                continue
            assert not check_dialog(frame, spec, storage=10**7, **{**row, **wrong}).ok, wrong


@pytest.mark.parametrize("factor", (1.0, 1.03))
@pytest.mark.parametrize("shift", SHIFTS)
def test_the_two_titles_of_a_research_are_told_apart_between_the_pixels(shift, factor):
    ask, busy = (as_scaled(rg.dialog(kind), shift, factor) for kind in ("ask", "upgrading"))
    with scaled.reading_scaled():
        assert dialog_state(ask, "lightning_spell", 9) == UPGRADE
        assert dialog_state(busy, "lightning_spell", 9) == UPGRADING
        assert dialog_state(busy, "lightning_spell", 8) == ""
        for frame in (ask, busy):
            assert x_shown(frame)
            assert dialog_state(frame, "archer_tower", 9) == ""


@pytest.mark.parametrize("shift", (-0.5, -0.4, -0.2, 0.0, 0.2, 0.3, 0.5))
def test_the_lab_counter_is_read_between_the_pixels(shift):
    """A single look at it fails at most shifts, and the shadow of a "1" is less black."""
    frame = drawn(rg.panel("lab"), shift, 0.3)
    with scaled.reading_scaled():
        assert read_fraction(frame, LAB_COUNTER, LAB_COUNTER_SCALE) == (1, 1)


def test_a_green_number_of_a_scaled_picture_is_never_believed_after_one_look(monkeypatch):
    looks, cores = [], glyphs.green_cores
    monkeypatch.setattr(glyphs, "green_cores", lambda crop: looks.append(1) or cores(crop))
    strip = np.zeros((750, 1200, 3), np.uint8)
    glyphs.read_green_number(strip, Region(100, 100, 80, 20))
    assert len(looks) == 1
    with scaled.reading_scaled():
        glyphs.read_green_number(strip, Region(100, 100, 80, 20))
    assert len(looks) > 3


@pytest.mark.parametrize("size", ((1446, 904), (1370, 856)))
@pytest.mark.parametrize("shift", (-0.5, -0.25, 0.0, 0.25, 0.5))
@pytest.mark.parametrize(
    "name", ("menu_touch89_elixir27", "menu_twice_p5_3", "menu_busy3top_0", "menu_e01_p4")
)
def test_the_rows_of_the_menu_are_found_between_the_pixels(name, shift, size):
    """None is joined to the next one, and one cut by the list's edge stays a cut one."""
    exact = row_boxes(menu_rig.panel(name))
    with scaled.reading_scaled():
        frame = drawn(menu_rig.panel(name), 0, shift, size)
        assert is_builder_menu(frame)  # the border of the other tabs is no part of their light
        boxes = row_boxes(frame)
    assert [(b.partial, b.header, b.selected) for b in boxes] == [
        (b.partial, b.header, b.selected) for b in exact
    ]
    assert all(abs(b.bottom - e.bottom) <= 2 for b, e in zip(boxes, exact, strict=True))


@pytest.mark.parametrize("shift", (-0.5, 0.0, 0.5))
def test_the_outline_of_a_war_base_is_no_digit_before_it(shift):
    with scaled.reading_scaled():
        bases = war_look(drawn(map_frame(True), shift, 0)).bases
    assert {base.number: base.stars for base in bases} == ENDED


@pytest.mark.parametrize("size", ((1294, 809), (1446, 904)))
@pytest.mark.parametrize("shift", (-0.45, 0.0, 0.45))
@pytest.mark.parametrize("card", ("barbarian_king_deployed", "wall_wrecker_deployed"))
def test_a_deployed_card_is_never_one_that_can_be_put_down(card, shift, size):
    """Half a pixel too high its rim is where that of an untouched card is. Such a card has no
    name, and only cards with a name are tapped (``with_known_units`` gives it none)."""
    frame = frames.put_state_card(frames.enemy_frame(3, battle=True), card, 400)
    with scaled.reading_scaled():
        bar = read_troop_bar(drawn(frame, 0, shift, size), frames.shipped_troop_bar_layout())
    slots = bar.slots if bar else ()
    assert all(slot.state is CardState.DEPLOYED or slot.unit is None for slot in slots)
    assert shift or [slot.state for slot in slots] == [CardState.DEPLOYED]


@pytest.mark.parametrize("shift", ((0.4, -0.45), (0.5, 0.5), (-0.5, 0.5), (0.0, 0.0)))
@pytest.mark.parametrize("name", ("heap_bar", "dark_front_bar", "pale_front_bar"))
def test_both_buttons_of_a_wall_bar_are_found_between_the_pixels(name, shift):
    """The hammer of the elixir button was missed there, and the wall left out."""
    with scaled.reading_scaled():
        buttons = read_wall_bar(drawn(bar_frame(name), *shift)).buttons
    assert [button.resource for button in buttons] == ["gold", "elixir"]
    for button, place in zip(buttons, (BARE_GOLD, BARE_ELIXIR), strict=True):
        assert abs(button.centre.x - place.x) <= 1 and abs(button.centre.y - place.y) <= 1
        assert button.price in (250_000, None)


def test_a_night_row_is_not_locked_because_its_price_was_not_read():
    """Walls got the gold of a building that was taken for locked."""
    frame = frames.data("night/menu_3.png").copy()
    boxes = [box for box in row_boxes(frame) if not (box.header or box.partial)]
    exact = next(r for r in (read_row(frame, b) for b in boxes) if r and r.name == "cannon")
    box = next(box for box in boxes if box.top == exact.top)
    assert (exact.price, exact.locked) == (1_800_000, False)
    frame[box.top : box.top + 30, 1164:1196] = frame[box.top + 10, 1000]  # no clock
    frame[box.top + 38 : box.top + 40, 1040:1168] = frame[box.top + 10, 1000]  # no digit whole
    with scaled.reading_scaled():
        row = read_row(frame, box)
    assert (row.price, row.locked) == (None, False)


def test_the_padlocks_of_the_night_laboratory_are_still_seen():
    with scaled.reading_scaled():
        frame = drawn(frames.data("night/menu_lab.png"), 0.4, -0.45)
        boxes = [box for box in row_boxes(frame) if not (box.header or box.partial)]
        assert len(boxes) == 8
        assert [read_row(frame, box).locked for box in boxes] == [False] * 4 + [True] * 4


def test_a_snowy_view_that_is_found_only_in_a_scaled_picture_is_the_true_one():
    """Snow keeps it below the limit in the exact picture; softer it passes, where it is."""
    probes = rig.shipped_upgrade_layout().view_probes
    assert not view_fit(live_bar(), probes).ok
    with scaled.reading_scaled():
        fit = view_fit(drawn(live_bar(), 0.5, 0.5), probes)
    assert fit.ok and fit.same_view(TAP_VIEW, DESELECT)


@pytest.mark.parametrize("shift", SHIFTS)
@pytest.mark.parametrize("name", WINDOWS)
def test_a_window_that_is_no_upgrade_dialog_is_closed_by_its_x(name, shift):
    with scaled.reading_scaled():
        frame = drawn(window(name), *shift)
        assert refused_window(frame) == WINDOWS[name]
        x = refused_x(frame)
    assert abs(x.x - DIALOG_X_POINT.x) <= 1 and abs(x.y - DIALOG_X_POINT.y) <= 1
