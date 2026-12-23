"""The readers of the rewards routine on crops of the real screens."""

import numpy as np
import pytest
from rewards_game import chest_screen, pass_screen, place, plain, profile_screen, r, village

from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.rewards_amount import cart_amounts
from cocbot.rewards_layout import CART_REFERENCE, PASS_BADGE, PROFILE_BADGE, PROFILE_TAB_BADGE
from cocbot.rewards_vision import (
    achievement_claims,
    badge,
    cart_button,
    chest_shown,
    continue_shown,
    find_cart,
    list_strip,
    pass_claims,
    pass_shown,
    pass_waits,
    profile_shown,
    tab_badge,
    track_strip,
)


def dimmed(frame, factor):
    return (frame.astype(np.float32) * factor).astype(np.uint8)


@pytest.mark.parametrize("factor", [1.0, 0.88])
def test_a_badge_is_a_red_square_with_a_number(factor):
    on = dimmed(village(pass_badge=True, profile_badge=True), factor)
    off = dimmed(village(), factor)
    for region in (PASS_BADGE, PROFILE_BADGE):
        assert badge(on, region) and not badge(off, region)
    plain_red = plain(60)
    plain_red[676:698, 195:217] = (40, 30, 220)
    assert not badge(plain_red, PASS_BADGE)


@pytest.mark.parametrize("factor", [1.0, 0.88])
def test_another_button_with_a_badge_is_not_the_pass(factor):
    frame = dimmed(village(pass_badge=True), factor)
    assert pass_waits(frame) and not pass_waits(dimmed(village(), factor))
    # Without a pass the event bar moves up: its calendar stands there, badge and all.
    frame[698:738, 150:215] = 235
    assert badge(frame, PASS_BADGE) and not pass_waits(frame)


@pytest.mark.parametrize("crop", ["cart", "cart_other"])
def test_the_cart_needs_its_label(crop):
    assert find_cart(village(), place()) is None
    seen = find_cart(village(cart=crop), place())
    assert seen is not None and abs(seen.x - place().x) <= 2 and abs(seen.y - place().y) <= 2
    # Selected, it shows amounts instead of "Collect".
    assert find_cart(village(cart="cart_selected"), place()) is None
    assert find_cart(village(cart=crop), Point(place().x + 60, place().y)) is None


def test_the_button_of_the_cart_only_under_its_name():
    frame = village(bar=True)
    button = cart_button(frame)
    assert button is not None and 610 <= button.x <= 698 and 562 <= button.y <= 640
    frame[512:556, 480:720] = 60
    assert cart_button(frame) is None and cart_button(village()) is None


@pytest.mark.parametrize(
    ("crop", "true"),
    [
        ("cart_selected", {"gold": 13_968_510, "elixir": 13_106_824, "dark_elixir": 150_000}),
        ("cart_selected_dim", {"gold": 15_000_000, "elixir": 15_000_000, "dark_elixir": 150_000}),
    ],
)
def test_the_amounts_are_never_read_too_low(crop, true):
    frame = plain(60)
    frame[190:275, 95:175] = r(crop)
    read = cart_amounts(frame, CART_REFERENCE)
    assert read is not None and read.keys() == true.keys()
    assert all(true[name] <= read[name] < 10 ** len(str(true[name])) for name in true)


def test_amounts_that_are_not_there_are_not_read():
    assert cart_amounts(village(cart="cart"), place()) is None
    frame = plain(60)
    frame[190:275, 95:175] = r("cart_selected")
    frame[206:219, 122:134] = 255  # two groups run together
    assert cart_amounts(frame, CART_REFERENCE) is None


@pytest.mark.parametrize("top", ["pass_top", "pass_top_dim"])
def test_the_pass_and_its_claims(top):
    frame = pass_screen({370: "gold", 600: "chest", 882: "dark"}, top=top)
    assert pass_shown(frame) and not profile_shown(frame)
    claims = pass_claims(frame)
    assert len(claims) == 3
    assert all(422 <= claim.y < 464 and claim.x >= 286 for claim in claims)


def test_a_claimed_card_and_one_under_the_panel_are_no_claims():
    assert pass_claims(pass_screen({492: "done"})) == []
    assert pass_claims(pass_screen({283: "hidden"})) == []
    # The word without its green card.
    frame = pass_screen({370: "gold"})
    frame[485:515, 286:600] = 60
    assert pass_claims(frame) == []


def test_the_chest_and_its_continue():
    assert [chest_shown(chest_screen(n)) for n in (4, 1, 0)] == [4, 1, 0]
    assert [continue_shown(chest_screen(n)) for n in (4, 1, 0)] == [False, False, True]
    assert not pass_shown(chest_screen(4))


def test_the_profile_its_badge_and_its_buttons():
    frame = profile_screen("profile_tab_2", (446, 526))
    assert profile_shown(frame) and not pass_shown(frame) and badge(frame, PROFILE_TAB_BADGE)
    claims = achievement_claims(frame)
    assert len(claims) == 2 and all(888 <= claim.x <= 1060 for claim in claims)
    empty = profile_screen("profile_tab", ())
    assert profile_shown(empty) and tab_badge(empty) is None and achievement_claims(empty) == []


def test_a_swipe_moves_the_view_and_a_claim_does_not():
    before = track_strip(pass_screen({370: "gold", 600: "chest"}, page=1))
    assert track_strip(pass_screen({370: "gold", 600: "done"}, page=1)).same(before)
    assert not track_strip(pass_screen({882: "gold"}, page=0)).same(before)
    top = list_strip(profile_screen("profile_tab", ()))
    assert not list_strip(profile_screen("profile_tab", (), page=1)).same(top)


@pytest.mark.parametrize("reader", [pass_shown, achievement_claims, continue_shown, cart_button])
def test_other_frame_sizes_are_refused(reader):
    with pytest.raises(VisionError):
        reader(np.zeros((720, 1280, 3), np.uint8))
