"""The search for an opponent that does not end (live 27.12.2026, 16:27)."""

from dataclasses import dataclass, field
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fakes import FakeClock
from frames import SIZE, data, shipped_classifier
from night_battle_game import BattleGame, battle_hand
from night_game import NightGame, inside, make_hand, make_travel
from test_night_run import Rig
from wide_game import SMALL, TAKEN, WideGame

from cocbot import night_attack
from cocbot.geometry import Point, Region, Size
from cocbot.night_attack import MAX_EMPTY, NightAttacker
from cocbot.night_battle import NightBattle
from cocbot.night_config import NightConfig
from cocbot.night_flow import NightFlow, Part
from cocbot.night_pace import FULL_S, HOME_S, NightFarm, NightOnce
from cocbot.night_result import BattleSummary, NightEnd, NightResult, NightStatus
from cocbot.night_run import NightReturn
from cocbot.night_search import CANCEL_S, FIND_S, MAX_CANCELS, find_base
from cocbot.night_state import NightLog
from cocbot.night_tap import KINDS
from cocbot.night_vision import search_page
from cocbot.state import Screen

PAGE = "night/search.png"
# By hand: the red button in the picture.
BUTTON = Region(529, 586, 140, 45)


@pytest.fixture
def page():
    return data(PAGE).copy()


# -- the page is known ----------------------------------------------------------------------------


def test_words_and_button_are_both_needed_and_lit(page):
    at = search_page(page)
    assert at is not None and inside(at, BUTTON)
    for region in (Region(396, 417, 406, 51), BUTTON):
        bare = page.copy()
        bare[region.y : region.y + region.h, region.x : region.x + region.w] = 250
        assert search_page(bare) is None
    assert search_page((page * 0.6).astype(np.uint8)) is None


@pytest.mark.parametrize(
    "name", ["scout.png", "battle.png", "result.png", "start.png", "army.png", "village.jpg"]
)
def test_no_other_night_picture_is_the_page(name):
    assert search_page(data(f"night/{name}")) is None


def wide_page() -> np.ndarray:
    """COMPOSED, no real 16:9 picture: the one of 16:10 in the middle, its edge drawn on."""
    side = round((TAKEN.width * 750 / TAKEN.height - SIZE.width) / 2)
    wide = cv2.copyMakeBorder(data(PAGE), 0, 0, side, side, cv2.BORDER_REPLICATE)
    return cv2.resize(wide, (TAKEN.width, TAKEN.height), interpolation=cv2.INTER_CUBIC)


@pytest.mark.parametrize("size", [TAKEN, Size(1333, 750), SMALL], ids=str)
def test_the_button_is_tapped_in_a_composed_16_9_picture(window_config, size):
    picture = cv2.resize(wide_page(), (size.width, size.height), interpolation=cv2.INTER_AREA)
    game = WideGame(window_config, picture)
    frame = game.device.screenshot()
    assert game.layout == "window" and search_page(frame) is not None
    assert shipped_classifier().classify(frame).screen is Screen.NIGHT_SEARCH
    point = game.tapped(search_page(frame))
    unit = size.height / 750
    assert abs(point.x - size.width / 2) <= 6 * unit and abs(point.y - 607 * unit) <= 6 * unit


# -- one search -----------------------------------------------------------------------------------


@dataclass
class SearchGame(BattleGame):
    """The clouds before a battle. ``found_at``: the base appears by itself (seconds); with
    the first tap on "Cancel" when it is "tap"."""

    place: str = "search"
    found_at: float | str | None = None
    # So many taps on "Cancel" do nothing.
    deaf: int = 0
    # What the game shows instead of the clouds from then on, and for how long.
    fade: float = 0.0
    cancels: list[Point] = field(default_factory=list)
    clock: FakeClock = field(default_factory=FakeClock)

    def _start(self):
        self.place, self.opened = "fight", self.clock()

    def screenshot(self):
        if self.place != "search":
            return super().screenshot()
        self.clock.sleep(0.1)
        if isinstance(self.found_at, float) and self.clock() >= self.found_at:
            if self.clock() >= self.found_at + self.fade:
                self._start()
                return super().screenshot()
            return np.full((SIZE.height, SIZE.width, 3), 200, np.uint8)
        return data(PAGE).copy()

    def tap(self, point):
        if self.place != "search":
            return super().tap(point)
        assert inside(point, BUTTON), point
        self.cancels.append(point)
        if self.found_at == "tap":
            self._start()
            super().tap(point)  # it arrives in the base
        elif len(self.cancels) > self.deaf:
            self.place = "village"


def test_an_endless_search_is_cancelled():
    game = SearchGame()
    assert NightBattle(battle_hand(game)).fight() is None
    assert len(game.cancels) == 1 and game.place == "village" and game.log == []
    assert FIND_S <= game.clock() <= FIND_S + CANCEL_S


def test_a_search_that_ends_in_time_is_left_alone():
    game = SearchGame(found_at=50.0)
    outcome = NightBattle(battle_hand(game)).fight()
    assert game.cancels == [] and outcome.stages == 2


@pytest.mark.parametrize("found_at", [FIND_S - 0.5, FIND_S + 0.3])
def test_a_base_that_appears_right_then_is_fought(found_at):
    game = SearchGame(found_at=found_at, fade=3.0)
    outcome = NightBattle(battle_hand(game)).fight()
    assert game.cancels == [] and outcome.stages == 2


def test_a_base_that_appears_with_the_tap_is_fought():
    """The tap may even put a troop down: then the battle has begun already."""
    game = SearchGame(found_at="tap")
    game.selected = 3
    outcome = NightBattle(battle_hand(game)).fight()
    assert len(game.cancels) == 1 and (outcome.stages, game.place) == (2, "village")


def test_a_tap_without_effect_is_repeated():
    game = SearchGame(deaf=1)
    assert find_base(battle_hand(game)) is False and len(game.cancels) == 2


def test_a_button_that_does_nothing_ends_the_trip():
    game = SearchGame(deaf=99)
    with pytest.raises(NightEnd, match="no village"):
        find_base(battle_hand(game))
    assert len(game.cancels) == MAX_CANCELS


# -- one trip ------------------------------------------------------------------------------------


@dataclass
class Trip(NightGame):
    """The night village with its search: ``finds`` says for each search whether it ends."""

    place: str = "night"
    finds: tuple[bool, ...] = ()
    searches: int = 0

    def tap(self, point):
        if self.place == "night" and inside(point, KINDS["battle"].band):
            self.place = "start"
        elif self.place == "start" and inside(point, KINDS["find_now"].band):
            self.place, self.searches = "search", self.searches + 1
        else:
            super().tap(point)


def attacker(monkeypatch, game, memory=None, **config):
    cfg = NightConfig(enabled=True, dry_run=False, until_star_bonus=False, **config)
    hand = make_hand(game, cfg, memory=memory or NightLog(None))
    monkeypatch.setattr(night_attack.NightArmy, "ensure", lambda _self: "")

    def fight():
        if game.searches <= len(game.finds) and game.finds[game.searches - 1]:
            game.place = "night"
            return night_attack.BattleOutcome(6, 2)
        return NightBattle(hand).fight()

    return NightAttacker(hand, fight=fight), hand


def test_the_search_is_tried_again_and_only_battles_count(monkeypatch):
    game = Trip(finds=(True, False, True))
    attack, hand = attacker(monkeypatch, game)
    assert attack(2) == BattleSummary(2, 12)
    assert game.searches == 3 and hand.memory.battles_today() == hand.memory.battles_here == 2


def test_after_a_few_empty_searches_the_battles_of_the_trip_end(monkeypatch):
    game = Trip(finds=(True,))
    attack, hand = attacker(monkeypatch, game)
    assert attack(3) == BattleSummary(1, 6, no_opponent=True)
    assert game.searches == 1 + MAX_EMPTY and game.place == "night"
    assert hand.memory.battles_today() == 1


@pytest.mark.parametrize("finds", [(False, True, False, *[True] * 4), (True,) * 5])
def test_the_budgets_are_enough_for_the_longest_trip(monkeypatch, finds):
    game = Trip(finds=finds)
    attack, _ = attacker(monkeypatch, game)
    assert attack(6).fought == 5 and game.place == "night"


def test_a_log_that_cannot_be_written_does_not_end_the_trip(monkeypatch):
    memory = NightLog(None)
    attack, _ = attacker(monkeypatch, Trip(finds=(False, True)), memory)

    def broken():
        raise OSError("full")

    monkeypatch.setattr(memory, "no_battle", broken)
    assert attack(1).fought == 1


def test_the_trip_goes_home_and_is_not_stuck(monkeypatch):
    game = Trip()
    attack, hand = attacker(monkeypatch, game)
    result = NightFlow(hand, make_travel(hand), attack).run(frozenset({Part.BATTLE}), 3)
    assert (result.status, result.battles) == (NightStatus.NO_OPPONENT, 0)
    assert game.place == "home" and game.searches == MAX_EMPTY


def test_the_next_trip_waits_the_backoff():
    cfg = NightConfig(enabled=True, dry_run=False)
    result = NightResult(NightStatus.NO_OPPONENT)
    assert NightFarm(cfg).after(result) == cfg.backoff_s
    memory = NightLog(None)
    once = NightOnce(cfg, memory)
    once.trip(None)
    memory.battle()
    memory.no_battle()
    once.after(result)
    assert once.ended == ""  # the one battle is still to come


def test_no_battle_never_counts_below_zero():
    memory = NightLog(None)
    memory.no_battle()
    assert memory.battles_today() == memory.battles_here == 0


# -- a run that starts on the page ----------------------------------------------------------------


def test_a_game_that_stands_there_comes_home():
    game = NightGame(place="search")

    def flow(_device):
        hand = make_hand(game)
        return NightFlow(hand, make_travel(hand))

    home = NightReturn(flow)
    assert Screen.NIGHT_SEARCH in home.handlers()
    home.handle(Rig().context(10, Screen.NIGHT_SEARCH))
    assert home.failed == 0 and game.place == "home"


FULL = {"gold": 6_000_000, "elixir": 6_000_000}


def test_with_full_storages_the_next_trip_leaves_the_time_to_the_home_village():
    """Live 28.12.: 94 trips in a row came home with the 6,000,000 they had found."""
    cfg = NightConfig(enabled=True, dry_run=False)
    won = NightResult(NightStatus.DONE, battles=3, stars=9, amounts={"start": FULL, "end": FULL})
    farm = SimpleNamespace(started=[])
    assert NightFarm(cfg, lambda: farm).after(won) == FULL_S < cfg.interval_s
    # Without a farm at home there is nothing better to do.
    assert NightFarm(cfg).after(won) == HOME_S


@pytest.mark.parametrize(
    ("start", "end", "stars"),
    [
        (FULL, FULL, 0),  # nothing won: that says nothing about the room
        (FULL, {**FULL, "gold": 5_000_000}, 9),  # something was bought
        ({**FULL, "elixir": 5_000_000}, FULL, 9),
        ({"gold": 6_000_000}, {"gold": 6_000_000}, 9),  # the elixir was not read
        ({}, {}, 9),
    ],
)
def test_storages_that_may_have_room_are_not_full(start, end, stars):
    result = NightResult(NightStatus.DONE, battles=3, stars=stars)
    result.amounts = {"start": start, "end": end}
    assert not result.storages_full
