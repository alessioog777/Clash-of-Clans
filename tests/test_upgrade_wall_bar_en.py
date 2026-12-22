"""The English wall bar of the live run of 19.12. on the village (captures/en/wall).

Run 29 tapped wall w1 and stopped upgrading for the run: the elixir "Upgrade" button was
not found ("0 beige elixir buttons with a white price"), the deselect was withheld ("the
view is not the zoomed-out village": snow over the forest probe) and the call ended
not_home with the wall still selected. The crops (no names, no chat) are cut from that
frame and pasted where it showed them: ``bar_en19`` Region(385, 515, 430, 145) ("Wall
(Level 13)": Info, Select Row, Upgrade 1 000 000 gold, Upgrade 1 000 000 elixir, a green
sale tag on each price), ``view_left_en19`` Region(106, 397, 230, 190) and
``view_right_en19`` Region(816, 378, 260, 202) (both view probes and the deselect grass,
everything their search sees).
"""

from dataclasses import replace

import cv2
import frames
import numpy as np
import upgrade_rig as rig
from fakes import FakeClock, FakeDevice

from cocbot.geometry import Point
from cocbot.upgrade_bar import hammer_mask
from cocbot.upgrade_bar_price import bar_price
from cocbot.upgrade_layout import BAR_ROW
from cocbot.upgrade_tap import WALL, UpgradeTapper
from cocbot.upgrade_view import ViewFit, is_grass, view_fit, view_kept
from cocbot.upgrade_vision import (
    eligible_button,
    find_bar_buttons,
    selection,
    template,
    wall_banner,
)

GOLD = Point(652, 603)
ELIXIR = Point(759, 603)
PRICE = 1_000_000
# The view of the wall tap of run 29: w1 (759, 226) was tapped at (731, 243).
TAP_VIEW = ViewFit(True, "", 1.005, -28.75, 18.05, 0.8)
DESELECT = Point(914, 437)
# Info and Select Row: never a target.
INFO, SELECT_ROW = Point(438, 600), Point(546, 600)


def live_bar() -> np.ndarray:
    frame = rig.home()
    frames.put(frame, frames.data("upgrade/view_left_en19.png"), Point(106, 397))
    frames.put(frame, frames.data("upgrade/view_right_en19.png"), Point(816, 378))
    frames.put(frame, frames.data("upgrade/bar_en19.png"), Point(385, 515))
    return frame


def tapper(window_config, frame, *, cost_cap=1_500_000, wall_view=TAP_VIEW):
    """A tapper on ``frame`` whose call tapped a wall on ``wall_view`` (None: no wall)."""
    files = rig.load_upgrade_files(window_config)
    device = FakeDevice([frame], frames.SIZE)
    tap = UpgradeTapper(
        device,
        frames.shipped_classifier(),
        files.layout,
        files.village.collect,
        FakeClock(),
        cost_cap=cost_cap,
    )
    tap._wall_view = wall_view
    return tap, device


def _taps(device):
    return [action[1] for action in device.actions if action[0] == "tap"]


# -- the bar -----------------------------------------------------------------------------


def test_both_upgrade_buttons_of_the_english_bar_are_found_with_their_prices():
    frame = live_bar()
    assert wall_banner(frame).ok and selection(frame) == "wall"
    gold, elixir = find_bar_buttons(frame)
    assert (gold.centre, gold.bg, gold.icon, gold.price_red) == (GOLD, "beige", "coin", False)
    assert (elixir.centre, elixir.bg, elixir.icon, elixir.price_red) == (
        ELIXIR,
        "beige",
        "drop",
        False,
    )
    assert eligible_button(frame, "elixir") == (elixir, "")
    assert eligible_button(frame, "gold") == (gold, "")
    assert (bar_price(frame, GOLD), bar_price(frame, ELIXIR)) == (PRICE, PRICE)


def test_the_whole_hammer_template_misses_the_elixir_button_the_hammer_alone_finds_it():
    frame = live_bar()
    image = template("upgrade/bar_hammer.png").image
    corner = Point(ELIXIR.x - 32, ELIXIR.y - 21)
    patch = frame[corner.y : corner.y + image.shape[0], corner.x : corner.x + image.shape[1]]
    whole = float(cv2.matchTemplate(patch, image, cv2.TM_CCOEFF_NORMED)[0, 0])
    alone = cv2.matchTemplate(patch, image, cv2.TM_CCOEFF_NORMED, mask=hammer_mask())
    assert whole < 0.85 <= float(alone[0, 0])


def test_info_select_row_and_the_map_show_no_hammer():
    frame = live_bar()
    centres = [button.centre for button in find_bar_buttons(frame)]
    assert centres == [GOLD, ELIXIR]
    assert all(abs(c.x - p.x) > 40 for c in centres for p in (INFO, SELECT_ROW))
    assert find_bar_buttons(rig.home()) == []
    # Only the bar row is searched.
    assert all(BAR_ROW.y <= c.y < BAR_ROW.y + BAR_ROW.h for c in centres)


def test_the_older_prices_are_still_read():
    for bar, price in (("bar_s5x10", 250_000), ("bar_live12", 750_000)):
        frame = rig.put_bar(rig.home(), bar, Point(280, 515))
        assert [bar_price(frame, b.centre) for b in find_bar_buttons(frame)[:2]] == [price] * 2


def test_the_elixir_button_is_tapped_never_info_or_select_row(window_config):
    tap, device = tapper(window_config, live_bar())
    outcome = tap.upgrade_button("elixir", ("gold",))
    assert outcome.sent
    assert _taps(device) == [ELIXIR]


def test_without_a_wall_tap_of_this_call_the_snowy_view_gets_no_button_tap(window_config):
    tap, device = tapper(window_config, live_bar(), wall_view=None)
    outcome = tap.upgrade_button("elixir", ("gold",))
    assert (outcome.sent, outcome.no_button) == (False, False)
    assert outcome.why == "the view is not the zoomed-out village"
    assert _taps(device) == []


def test_a_bar_price_over_the_cost_cap_gets_no_tap(window_config):
    tap, device = tapper(window_config, live_bar(), cost_cap=PRICE - 1)
    outcome = tap.upgrade_button("elixir", ("gold",))
    assert (outcome.sent, outcome.no_button, outcome.other_button) == (False, True, False)
    assert f"the bar price {PRICE} is over the cost cap {PRICE - 1}" in outcome.why
    assert _taps(device) == []


# -- the deselect ------------------------------------------------------------------------


def test_snow_hides_the_view_but_the_probes_stand_where_the_wall_tap_found_them():
    frame = live_bar()
    probes = rig.shipped_upgrade_layout().view_probes
    assert not view_fit(frame, probes).ok
    assert view_kept(frame, probes, TAP_VIEW)
    for moved in (replace(TAP_VIEW, dx=TAP_VIEW.dx + 6), replace(TAP_VIEW, dy=TAP_VIEW.dy - 6)):
        assert not view_kept(frame, probes, moved)
    assert not view_kept(frame, probes, replace(TAP_VIEW, scale=1.045))


def test_the_deselect_point_lies_on_plain_grass_off_the_bar():
    point = TAP_VIEW.map(rig.shipped_upgrade_layout().deselect)
    assert point == DESELECT
    assert is_grass(live_bar(), point).ok
    assert not (380 <= point.x <= 820 and point.y >= 515)


def test_the_selected_wall_is_deselected_on_the_wall_taps_view(window_config):
    tap, device = tapper(window_config, live_bar())
    outcome = tap.deselect(selected=WALL)
    assert outcome.sent
    assert _taps(device) == [DESELECT]


def test_without_a_wall_tap_of_this_call_the_deselect_is_not_sent(window_config):
    tap, device = tapper(window_config, live_bar(), wall_view=None)
    outcome = tap.deselect(selected=WALL)
    assert (outcome.sent, outcome.why) == (False, "the view is not the zoomed-out village")
    assert _taps(device) == []


def test_a_view_that_moved_since_the_wall_tap_gets_no_deselect(window_config):
    moved = replace(TAP_VIEW, dx=TAP_VIEW.dx + 8)
    tap, device = tapper(window_config, live_bar(), wall_view=moved)
    assert not tap.deselect(selected=WALL).sent
    assert _taps(device) == []
