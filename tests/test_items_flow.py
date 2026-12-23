import pytest
from items_game import FakeItemsGame, is_village

from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.items_flow import ItemsFlow, ItemsStatus
from cocbot.items_layout import SELL_FORBIDDEN
from cocbot.items_tap import ItemsError, check_point, inside


class Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def flow(game, *, dry_run=False, dumps=None, on_bag=None, device=None, before_use=None):
    clock = Clock()
    return ItemsFlow(
        device or game,
        is_village,
        dry_run=dry_run,
        dump=lambda frame, label: (dumps if dumps is not None else []).append(label),
        sleep=clock.sleep,
        clock=clock,
        on_bag=on_bag,
        before_use=before_use,
    )


def test_a_potion_is_used_and_the_village_comes_back():
    game = FakeItemsGame()
    result = flow(game).use_item("power_potion")
    assert result.status is ItemsStatus.USED
    assert result.taps == ["bag_open", "item_slot", "item_use", "bag_x"]
    assert game.taps == [Point(1013, 707), Point(155, 290), Point(795, 570), Point(1133, 136)]
    assert game.state == "village"


def test_dry_run_checks_the_dialog_and_never_taps_use():
    game = FakeItemsGame()
    result = flow(game, dry_run=True).use_item("builder_potion")
    assert result.status is ItemsStatus.DRY_RUN
    assert result.taps == ["bag_open", "item_slot", "dialog_x", "bag_x"]
    assert Point(795, 570) not in game.taps
    assert result.lines == ["would use builder_potion"]
    assert game.state == "village"


def test_a_wrong_title_is_closed_without_use():
    game = FakeItemsGame(opens={"power_potion": "super_potion"})
    dumps = []
    result = flow(game, dumps=dumps).use_item("power_potion")
    assert result.status is ItemsStatus.WRONG_TITLE
    assert "super_potion" in result.reason
    assert result.taps == ["bag_open", "item_slot", "dialog_x", "bag_x"]
    assert dumps == ["items_wrong_title"]
    assert game.state == "village"


def test_a_dialog_without_use_is_closed():
    # The right title without "Use" (only "Sell"): never seen on a potion, so checked.
    game = FakeItemsGame(buttons="buttons_sell_only")
    result = flow(game).use_item("resource_potion")
    assert result.status is ItemsStatus.NO_USE
    assert result.taps == ["bag_open", "item_slot", "dialog_x", "bag_x"]
    assert game.state == "village"


@pytest.mark.parametrize("after", ["confirm", "same"])
def test_a_dialog_after_use_is_dumped_and_closed_by_its_x_only(after):
    game = FakeItemsGame(after_use=after)
    dumps = []
    result = flow(game, dumps=dumps).use_item("hero_potion")
    assert result.status is ItemsStatus.UNKNOWN
    assert result.taps == ["bag_open", "item_slot", "item_use", "dialog_x"]
    assert dumps == ["items_unknown"]
    assert game.state == "bag"


def test_an_unknown_screen_after_use_is_dumped_and_nothing_tapped():
    game = FakeItemsGame(after_use="unknown")
    dumps = []
    result = flow(game, dumps=dumps).use_item("research_potion")
    assert result.status is ItemsStatus.UNKNOWN
    assert result.taps == ["bag_open", "item_slot", "item_use"]
    assert dumps == ["items_unknown"]


def test_nothing_is_tapped_away_from_the_village():
    game = FakeItemsGame(state="bag")
    result = flow(game).use_item("power_potion")
    assert result.status is ItemsStatus.NOT_READY
    assert game.taps == []


def test_the_potion_is_logged_right_before_use():
    game = FakeItemsGame()
    seen = []
    result = flow(game, before_use=lambda item: seen.append((item, list(game.taps)))).use_item(
        "power_potion"
    )
    assert result.status is ItemsStatus.USED
    assert seen == [("power_potion", [Point(1013, 707), Point(155, 290)])]


def test_no_use_when_the_potion_log_cannot_be_written():
    def refuse(item):
        raise OSError("disk full")

    game = FakeItemsGame()
    result = flow(game, before_use=refuse).use_item("power_potion")
    assert result.status is ItemsStatus.UNKNOWN and "disk full" in result.reason
    assert result.taps == ["bag_open", "item_slot", "dialog_x", "bag_x"]
    assert Point(795, 570) not in game.taps
    assert game.state == "village"


def test_an_item_the_backpack_does_not_show_is_not_tapped():
    game = FakeItemsGame()
    found = []
    result = flow(game, on_bag=found.append).use_item("power_potion")
    assert len(found) == 1
    game = FakeItemsGame()
    # The pet potion was never seen in colour; it has no Use either.
    with pytest.raises(ValueError):
        flow(game).use_item("pet_potion")
    with pytest.raises(ValueError):
        flow(game).use_item("wall_ring")
    assert result.status is ItemsStatus.USED


def test_a_dry_run_device_ends_the_call_after_its_first_tap():
    game = FakeItemsGame()
    result = flow(game, device=DryRunDevice(game)).use_item("power_potion")
    assert result.status is ItemsStatus.DRY_RUN
    assert result.taps == ["bag_open"]
    assert game.taps == []


def test_sell_is_a_forbidden_area_for_every_kind():
    for kind in ("item_slot", "item_use", "dialog_x", "bag_x", "treat_use"):
        with pytest.raises(ItemsError):
            check_point(kind, Point(403, 570))
    assert inside(Point(403, 570), SELL_FORBIDDEN)
    with pytest.raises(ItemsError, match="outside the band"):
        check_point("item_use", Point(1150, 700))
    with pytest.raises(ItemsError, match="no kind"):
        check_point("sell", Point(403, 570))


def test_a_loot_treat_is_used_and_the_bar_closed():
    game = FakeItemsGame()
    seen = []

    def choose(cards):
        seen.extend(cards)
        return cards[2], ["cake: use"]

    result = flow(game).use_treat(choose)
    assert result.status is ItemsStatus.USED
    assert result.taps == ["box", "treat_use", "box"]
    assert game.taps == [Point(921, 712), Point(713, 533), Point(921, 712)]
    assert len(seen) == 4
    assert game.state == "village"


def test_a_treat_that_asks_once_more_is_used():
    game = FakeItemsGame(after_treat="treat")
    result = flow(game).use_treat(lambda cards: (cards[2], []))
    assert result.status is ItemsStatus.USED
    assert result.taps == ["box", "treat_use", "item_use", "box"]
    assert game.taps[2] == Point(795, 570) and game.state == "village"


def test_the_window_of_a_treat_that_stays_is_dumped():
    game = FakeItemsGame(after_treat="treat", after_window="treat")
    dumps = []
    result = flow(game, dumps=dumps).use_treat(lambda cards: (cards[2], []))
    assert result.status is ItemsStatus.UNKNOWN
    assert result.taps == ["box", "treat_use", "item_use"] and dumps == ["items_unknown"]


@pytest.mark.parametrize("window", ["dialog:builder_potion", "confirm"])
def test_another_window_after_a_treat_is_not_answered(window):
    result = flow(FakeItemsGame(after_treat=window)).use_treat(lambda cards: (cards[2], []))
    assert result.status is ItemsStatus.UNKNOWN and result.taps == ["box", "treat_use"]


def test_no_treat_chosen_closes_the_bar():
    game = FakeItemsGame()
    result = flow(game).use_treat(lambda cards: (None, []))
    assert result.status is ItemsStatus.NOTHING
    assert result.taps == ["box", "box"]


def test_a_treat_in_dry_run_is_not_used():
    game = FakeItemsGame()
    result = flow(game, dry_run=True).use_treat(lambda cards: (cards[2], []))
    assert result.status is ItemsStatus.DRY_RUN
    assert result.taps == ["box", "box"]


def test_an_unknown_screen_after_a_treat_is_dumped_without_a_tap():
    game = FakeItemsGame(after_treat="unknown")
    dumps = []
    result = flow(game, dumps=dumps).use_treat(lambda cards: (cards[2], []))
    assert result.status is ItemsStatus.UNKNOWN
    assert result.taps == ["box", "treat_use"]
    assert dumps == ["items_unknown"]


def test_looking_into_the_backpack_taps_no_item():
    game = FakeItemsGame()
    result = flow(game, on_bag=lambda frame: None).look_bag()
    assert result.status is ItemsStatus.NOTHING
    assert result.taps == ["bag_open", "bag_x"]
