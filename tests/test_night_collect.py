import pytest
from night_game import NightGame, make_hand, make_travel, night, patch_counters

from cocbot.night_bubbles import night_bubbles
from cocbot.night_collect import NightCollector
from cocbot.night_config import NightConfig
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_state import NightLog


def seen(name):
    return {bubble.kind: (bubble.at.x, bubble.at.y) for bubble in night_bubbles(night(name))}


def test_the_bubbles_of_every_view():
    assert seen("village.jpg") == {
        "elixir": (449, 333),
        "gold": (848, 324),
        "gem": (594, 196),
        "clock": (728, 386),
    }
    assert set(seen("village_shifted.jpg")) == {"elixir", "gold", "clock"}
    assert set(seen("village_zoomed.jpg")) == {"clock"}
    # The second part of the map shows them larger.
    assert seen("outpost.jpg") == {"gold": (429, 482)}
    assert seen("outpost_zoomed.jpg") == {"elixir": (757, 322)}


def test_nothing_else_is_a_bubble():
    assert seen("clock_moved.jpg") == {}
    assert seen("menu_1.png") == {}


def collector(monkeypatch, game, **config):
    patch_counters(monkeypatch, game)
    hand = make_hand(game, NightConfig(enabled=True, dry_run=False, **config))
    return hand, NightCollector(hand, make_travel(hand))


def test_both_parts_of_the_map_are_collected_and_the_clock_is_left(monkeypatch):
    game = NightGame(place="night")
    hand, collect = collector(monkeypatch, game)
    collect.bubbles()
    assert hand.result.collected == ["elixir", "gold", "gem", "gold"]
    assert game.bubbles == {"clock"} and not game.outpost_bubble
    assert (game.place, game.view, game.swipes) == (
        "night",
        "village.jpg",
        ["to_outpost", "to_village"],
    )


@pytest.mark.parametrize(("after", "swipes"), [(2, 2), (9, 2)])
def test_a_second_swipe_leads_to_the_outpost(monkeypatch, after, swipes):
    game = NightGame(place="night", outpost_after=after)
    hand, collect = collector(monkeypatch, game)
    collect.bubbles()
    assert game.swipes.count("to_outpost") == swipes
    assert game.outpost_bubble == (after > swipes)
    assert any("outpost" in note for note in hand.result.notes) == (after > swipes)


def test_no_second_swipe_across_a_window(monkeypatch):
    game = NightGame(place="night", fault="strange_swipe")
    _, collect = collector(monkeypatch, game)
    with pytest.raises(NightEnd):
        collect.bubbles()
    assert game.swipes.count("to_outpost") == 1


def test_a_full_storage_skips_only_its_own_kind(monkeypatch):
    game = NightGame(place="night", elixir=5000)
    hand, collect = collector(monkeypatch, game, elixir_capacity=5000, gold_capacity=10**6)
    collect.bubbles()
    assert "elixir" in game.bubbles
    assert hand.result.collected == ["gold", "gem", "gold"]


def test_a_bubble_that_stays_is_tapped_once_and_noted(monkeypatch):
    game = NightGame(place="night", fault="no_collect", outpost_bubble=False)
    hand, collect = collector(monkeypatch, game)
    collect.bubbles()
    assert hand.result.collected == [] and len(game.taps) == 3
    assert any("stayed" in note for note in hand.result.notes)


def test_a_counter_that_falls_ends_the_trip(monkeypatch):
    game = NightGame(place="night", fault="pays")
    _, collect = collector(monkeypatch, game)
    with pytest.raises(NightEnd) as end:
        collect.bubbles()
    assert end.value.status is NightStatus.UNVERIFIED and len(game.taps) == 1


def test_the_cart_is_emptied_and_closed(monkeypatch):
    game = NightGame(place="night", in_cart=700)
    hand, collect = collector(monkeypatch, game)
    collect.cart()
    assert hand.result.collected == ["cart"] and game.elixir == 1700
    assert hand.tapper.sent == ["cart", "cart_collect", "x_cart"] and game.place == "night"


def test_an_empty_cart_is_closed_without_a_claim(monkeypatch):
    game = NightGame(place="night")
    hand, collect = collector(monkeypatch, game)
    collect.cart()
    assert hand.result.collected == [] and game.place == "night"


def test_the_cart_waits_while_the_elixir_is_full(monkeypatch):
    game = NightGame(place="night", elixir=990, in_cart=700)
    _, collect = collector(monkeypatch, game, elixir_capacity=1000)
    collect.cart()
    assert game.taps == []


def test_the_free_boost_is_used_once_while_something_is_built(monkeypatch):
    game = NightGame(place="night", builders=(1, 2))
    hand, collect = collector(monkeypatch, game)
    collect.clock_tower()
    assert hand.result.collected == ["boost"]
    assert hand.tapper.sent == ["clock", "free_boost", "boost_go"]
    collect.clock_tower()
    assert len(game.taps) == 3


@pytest.mark.parametrize("why", ["idle", "no_bubble", "just_boosted"])
def test_the_clock_tower_is_left_alone(monkeypatch, why):
    game = NightGame(place="night", builders=(2, 2) if why == "idle" else (1, 2))
    if why == "no_bubble":
        game.bubbles.discard("clock")
    hand, collect = collector(monkeypatch, game)
    if why == "just_boosted":
        hand.memory.boosted()
    collect.clock_tower()
    assert game.taps == []


def test_no_boost_when_it_cannot_be_noted(monkeypatch, tmp_path):
    (tmp_path / "file").write_text("x")
    game = NightGame(place="night", lab=(0, 1))
    hand, collect = collector(monkeypatch, game)
    hand.memory = NightLog(tmp_path / "file" / "night.json")
    with pytest.raises(NightEnd) as end:
        collect.clock_tower()
    assert end.value.status is NightStatus.UNREADABLE
    assert hand.tapper.sent == ["clock", "free_boost"]
