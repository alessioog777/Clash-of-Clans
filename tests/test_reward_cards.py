"""The cards of the reward popup, read from crops of real popups, and the choice."""

from dataclasses import replace

import frames
import numpy as np
import pytest
from reward_frames import SHOWN, popup, shipped_rules

from cocbot.errors import AttackError, VisionError
from cocbot.geometry import Point, Size
from cocbot.reward_cards import (
    Card,
    check_reward_point,
    choose,
    load_reward_rules,
    parse_reward_settings,
    read_cards,
)
from cocbot.vision import TEMPLATES_DIR

FARM = ("gold", "elixir", "dark_elixir")
WAR = ("troop", "gold", "elixir", "dark_elixir")


@pytest.mark.parametrize("name", sorted(SHOWN))
def test_the_cards_of_real_popups_are_read(name):
    cards = read_cards(popup(name), shipped_rules())
    assert tuple(card.label() for card in cards) == SHOWN[name]


def test_a_card_is_tapped_on_its_icon():
    cards = read_cards(popup("r448"), shipped_rules())
    assert [card.point for card in cards] == [Point(332, 340), Point(599, 355), Point(867, 357)]


@pytest.mark.parametrize(
    ("name", "farm", "war"),
    [
        ("r448", "gold", "bag_of_frostmites"),
        # The resource is full: the farm takes nothing, the game keeps its card.
        ("b110", None, "frost_yeti"),
        ("d649", None, "ice_minion"),
    ],
)
def test_the_choice_of_farm_and_war(name, farm, war):
    cards = read_cards(popup(name), shipped_rules())
    for order, wanted in ((FARM, farm), (WAR, war)):
        card = choose(cards, order)
        assert (None if card is None else card.name) == wanted


def test_an_elixir_title_over_a_black_drop_is_no_elixir():
    # The "Elixir" of a dark elixir card: its drop is black.
    frame = popup("b110", skip=("mid_icon",))
    frame[323:387, 567:631] = (20, 15, 20)
    names = [card.name for card in read_cards(frame, shipped_rules())]
    assert names == ["rock", "frost_yeti"]


def test_two_titles_on_one_card_make_it_unrecognised():
    frame = popup("r448")
    frames.put(frame, frames.data("en/reward_b110_right_title.png"), Point(771, 405))
    cards = read_cards(frame, shipped_rules())
    assert [card.name for card in cards] == ["rock", "gold"]
    assert choose(cards, WAR).name == "gold"


def test_other_frame_sizes_and_popups_without_titles_give_no_cards():
    rules = shipped_rules()
    assert read_cards(np.zeros((720, 1280, 3), np.uint8), rules) == ()
    assert read_cards(popup("r448", skip=("left_title", "mid_title", "right_title")), rules) == ()


def test_a_card_without_title_or_with_unknown_name_is_never_chosen():
    cards = read_cards(popup("r448", skip=("mid_title",)), shipped_rules())
    assert [card.name for card in cards] == ["rock", "bag_of_frostmites"]
    assert choose(cards, FARM) is None


def test_choose_takes_names_and_kinds_in_order_and_skips_full_cards():
    gold = Card("gold", "resource", True, Point(599, 355), 1.0)
    elixir = Card("elixir", "resource", False, Point(599, 355), 1.0)
    yeti = Card("frost_yeti", "troop", False, Point(866, 355), 1.0)
    assert choose([gold, yeti], FARM) is None
    assert choose([replace(gold, full=False), yeti], FARM).name == "gold"
    assert choose([elixir, yeti], ("troop", "resource")).name == "frost_yeti"
    assert choose([elixir, yeti], ("resource",)).name == "elixir"


def test_the_tap_point_must_lie_on_the_cards():
    check_reward_point(Point(599, 355), Size(1200, 750))
    for point in (Point(600, 120), Point(60, 590), Point(1150, 400)):
        with pytest.raises(AttackError):
            check_reward_point(point, Size(1200, 750))
    with pytest.raises(AttackError):
        check_reward_point(Point(599, 355), Size(1280, 720))


def test_the_shipped_settings_farm_by_default():
    settings = shipped_rules().settings
    assert settings.enabled and settings.mode == "farm"
    assert settings.order == FARM
    assert replace(settings, mode="war").order == WAR


GOOD = {"enabled": True, "mode": "farm", "farm_order": ["gold"], "war_order": ["troop"]}


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "clan"},
        {"enabled": "yes"},
        {"farm_order": []},
        {"farm_order": ["gems"]},
        {"war_order": "troop"},
        {"extra": 1},
    ],
)
def test_bad_settings_are_refused(change):
    with pytest.raises(VisionError):
        parse_reward_settings({**GOOD, **change}, "reward.toml")


def test_pictures_are_needed(tmp_path):
    path = tmp_path / "reward.toml"
    path.write_text('enabled = true\nmode = "war"\nfarm_order = ["gold"]\nwar_order = ["troop"]\n')
    with pytest.raises(VisionError):
        load_reward_rules(path, tmp_path)
    rules = load_reward_rules(path, TEMPLATES_DIR)
    assert rules.settings.order == ("troop",)
    assert "dark_elixir" not in rules.titles
