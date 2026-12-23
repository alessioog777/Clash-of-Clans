"""Whole calls of the rewards routine against the offline game."""

from dataclasses import replace

import pytest
from fakes import FakeClock
from rewards_game import BUTTONS_Y, COLLECT, RewardsGame, inside, place, speed_up

from cocbot.farm_config import FarmConfig
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.rewards_cart import cart_possible, cart_worth
from cocbot.rewards_result import RewardStatus as S
from cocbot.rewards_state import RewardLog
from cocbot.rewards_tap import KINDS, DryStop, RewardsError, RewardTapper, check_point


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    speed_up(monkeypatch)


def full_game(**changes) -> RewardsGame:
    values = {
        "cart": True,
        "pages": [{370: "gold"}, {370: "done", 600: "chest", 882: "dark"}],
        "lists": [[BUTTONS_Y[0]], [], [BUTTONS_Y[1]]],
    }
    return RewardsGame(**{**values, **changes})


def in_village(game: RewardsGame) -> bool:
    return game.screen == "village" and not game.selected


def test_everything_is_collected_and_the_village_is_back(config):
    game, memory = full_game(), RewardLog(None)
    result = game.flow(config, memory=memory).run()
    assert result.status is S.CLAIMED, result.reason
    assert result.claimed == ["loot_cart"] + ["pass_card"] * 3 + ["achievement"] * 2
    assert (game.cards, game.achievements) == (0, 0) and in_village(game)
    assert result.taps.count("chest") == 4 and result.taps.count("continue") == 1
    assert memory.claimed_today() == 6


def test_nothing_waiting_sends_nothing(config):
    game = RewardsGame()
    assert game.flow(config).run().status is S.NOTHING
    assert game.actions == []


@pytest.mark.parametrize("off", ["loot_cart", "season_pass", "achievements"])
def test_each_source_can_be_switched_off(config, off):
    result = full_game().flow(config, **{off: False}).run()
    kind = {"loot_cart": "loot_cart", "season_pass": "pass_card", "achievements": "achievement"}
    assert kind[off] not in result.claimed and len(set(result.claimed)) == 2


def test_a_look_opens_and_claims_nothing(config):
    game, memory = full_game(), RewardLog(None)
    result = game.flow(config, memory=memory, dry_run=True).run()
    assert result.status is S.DRY_RUN and result.claimed == [] and memory.claimed_today() == 0
    assert set(result.would) == {"loot_cart", "pass_card", "achievement"}
    assert (game.cards, game.achievements) == (3, 2) and in_village(game)
    assert not {"cart_collect", "pass_claim", "achievement", "chest"} & set(result.taps)


def test_a_dry_device_ends_at_the_first_input(config):
    game = full_game()
    flow = game.flow(config, device=DryRunDevice(game))
    assert flow.run().status is S.DRY_RUN
    assert game.taps == [] and not flow.selected


def test_the_limits_of_a_call_and_a_day(config):
    game = full_game()
    assert len(game.flow(config, max_per_call=2).run().claimed) == 2 and in_village(game)
    game, memory = full_game(), RewardLog(None)
    memory.record("pass_card")
    result = game.flow(config, memory=memory, max_per_day=2).run()
    assert result.claimed == ["loot_cart"] and in_village(game)


def test_a_claim_that_cannot_be_noted_is_not_tapped(config, tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    memory = RewardLog(tmp_path / "file" / "rewards.json")
    game = full_game()
    result = game.flow(config, memory=memory).run()
    assert result.status is S.REFUSED and in_village(game), result.reason
    assert not {"cart_collect", "pass_claim", "achievement"} & set(result.taps)
    assert (game.cards, game.achievements) == (3, 2)


# -- the cart -----------------------------------------------------------------------------
def test_full_storages_leave_the_cart_untouched(config):
    game = RewardsGame(cart=True)
    game.hud.update(gold=9_990_000, elixir=9_990_000)
    assert game.flow(config).run().status is S.NOTHING and game.actions == []


def test_a_cart_not_worth_it_is_only_looked_at(config):
    game = RewardsGame(cart=True)
    game.hud.update(gold=6_000_000)
    result = game.flow(config).run()
    assert result.status is S.NOTHING and result.taps == ["cart", "deselect"]
    assert in_village(game)


def test_the_cart_is_found_after_zooming_out(config):
    game = RewardsGame(cart=True, zoom=3)
    result = game.flow(config).run()
    assert result.claimed == ["loot_cart"], result.reason
    assert "zoom" in result.taps and game.zoom == 0


def test_a_collect_without_effect_is_reported(config):
    game, saved = RewardsGame(cart=True, fault="collect_ignored"), []
    result = game.flow(config, saved=saved).run()
    assert result.status is S.REFUSED and "no storage grew" in result.reason
    assert saved == ["rewards_unexpected"] and in_village(game)
    assert sum(inside(point, COLLECT) for point in game.taps) == 1


def test_a_selection_that_stays_ends_the_call(config):
    game = RewardsGame(cart=True, fault="deselect_ignored", pages=[{370: "gold"}])
    flow = game.flow(config)
    assert flow.run().status is S.STUCK and flow.selected and game.cards == 1


def farm(config, **changes) -> FarmConfig:
    values = {"gold_capacity": 10_000_000, "elixir_capacity": 10_000_000}
    return replace(config.farm, dark_elixir_capacity=0, **{**values, **changes})


@pytest.mark.parametrize(
    ("gold", "elixir", "amounts", "worth"),
    [
        (4_000_000, 9_000_000, None, True),
        (4_000_001, 9_000_000, None, False),
        (9_000_000, 1_000_000, {"gold": 5, "elixir": 0}, True),  # all of it fits
        (9_999_999, 1_000_000, {"gold": 5, "elixir": 0}, False),  # no elixir in it
        (5_000_000, 5_000_000, {"gold": 5_000_000, "elixir": 5_000_000}, True),
        (5_000_000, 5_000_000, {"gold": 5_000_001, "elixir": 1}, False),
        (5_000_000, 5_000_000, {"gold": 1, "dark_elixir": 1}, False),  # capacity unknown
        (None, 5_000_000, {"gold": 1}, False),
    ],
)
def test_when_the_cart_is_worth_it(config, gold, elixir, amounts, worth):
    hud = {"gold": gold, "elixir": elixir, "dark_elixir": 5}
    assert bool(cart_worth(hud, amounts, farm(config), 0.4)) is worth


def test_without_a_capacity_or_a_reading_no_cart(config):
    hud = {"gold": 1, "elixir": None}
    assert "capacity" in cart_possible(hud, farm(config, gold_capacity=0, elixir_capacity=0))
    assert "readable" in cart_possible(hud, farm(config))
    assert cart_possible(hud, farm(config, elixir_capacity=0)) == ""


# -- what goes wrong ----------------------------------------------------------------------
def test_an_unknown_screen_is_never_tapped_and_stops_the_routine(config):
    game, saved = full_game(cart=False, fault="no_pass"), []
    result = game.flow(config, saved=saved).run()
    assert result.status is S.STUCK and saved == ["rewards_unexpected"]
    assert game.screen == "strange" and result.taps == ["pass_open"]


def test_a_claim_without_effect_closes_the_pass_and_the_rest_goes_on(config):
    game = full_game(cart=False, fault="claim_ignored")
    result = game.flow(config).run()
    assert result.status is S.REFUSED and result.claimed == [] and in_village(game)
    assert result.taps.count("pass_claim") == 1 and result.taps.count("achievement") == 1


def test_a_pass_that_does_not_close_is_stuck(config):
    game = full_game(cart=False, fault="x_ignored")
    result = game.flow(config).run()
    assert result.status is S.STUCK and result.taps.count("pass_x") == 2


@pytest.mark.parametrize("fault", ["popup_on_cart", "popup_at_end"])
def test_a_popup_in_the_way_does_not_stop_the_routine_for_good(config, fault):
    game = RewardsGame(cart=fault == "popup_on_cart", pages=[{370: "gold"}], fault=fault)
    flow = game.flow(config)
    result = flow.run()
    assert result.status is S.SKIPPED and game.screen == "popup"
    # A bar may still be open below it: the next village tick looks.
    assert flow.selected is (fault == "popup_on_cart")


@pytest.mark.parametrize(
    "waiting", [{"pages": [{370: "gold"}, {600: "done"}]}, {"lists": [[], [BUTTONS_Y[0]]]}]
)
def test_nothing_is_swiped_on_a_screen_that_is_gone(config, waiting):
    game = RewardsGame(fault="leaves", leaves_after=8, **waiting)
    result = game.flow(config).run()
    assert result.status is S.STUCK and "not shown any more" in result.reason
    assert not any(action[0] == "swipe" for action in game.actions)


def test_fewer_gems_are_a_danger(config):
    result = full_game(fault="gems").flow(config).run()
    assert result.status is S.DANGER and "2000" in result.reason


def test_no_plain_village_no_tap(config):
    game = full_game(screen="strange")
    assert game.flow(config).run().status is S.NOT_READY and game.actions == []


def test_tidy_takes_a_left_bar_away(config):
    game = RewardsGame(cart=True, selected=True)
    flow = game.flow(config)
    assert flow.tidy() and in_village(game) and not flow.selected


# -- the tapper ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kind", "point"),
    [
        ("pass_claim", Point(200, 440)),  # the price panel
        ("pass_claim", Point(600, 300)),  # the golden row
        ("achievement", Point(975, 90)),  # the tabs
        ("cart", Point(1130, 370)),  # "Free!"
        ("cart", Point(60, 660)),  # Battle
        ("deselect", Point(1120, 680)),  # the shop
        ("pass_x", Point(300, 650)),
        ("shop", Point(1120, 680)),
    ],
)
def test_forbidden_points_are_refused(kind, point):
    with pytest.raises(RewardsError):
        check_point(kind, point)


def test_every_real_point_is_allowed():
    check_point("cart", place())
    check_point("pass_claim", Point(447, 442))
    check_point("achievement", Point(969, 475))


def test_the_budget_and_the_dry_stop():
    game, clock = RewardsGame(), FakeClock()
    tapper = RewardTapper(DryRunDevice(game), clock.sleep)
    for _ in range(KINDS["pass_x"].budget):
        with pytest.raises(DryStop):
            tapper.tap("pass_x", Point(1158, 45))
    with pytest.raises(RewardsError, match="budget"):
        tapper.tap("pass_x", Point(1158, 45))
    assert game.actions == []
