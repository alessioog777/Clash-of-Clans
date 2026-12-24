from dataclasses import replace

import pytest
from night_game import NightGame, make_hand, make_travel, patch_counters

from cocbot.geometry import Point
from cocbot.night_config import NightConfig
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_rows import NightDialog, NightRow, Paid
from cocbot.night_state import NightLog
from cocbot.night_troop import BUTTON
from cocbot.night_upgrade import NightUpgrader, next_research, next_upgrade
from cocbot.state import Resources

CFG = NightConfig()
RICH = Resources(gold=5_000_000, elixir=5_000_000)
STAR_ROW = ("menu_1.png", 312)


def row(name, price=1000, *, resource=Paid.GOLD, white=True, **more):
    more.setdefault("level", 5)
    return NightRow(0, name, count=1, price=price, affordable=white, resource=resource, **more)


def pick(rows, have=RICH, cfg=CFG, planned=False, skip=frozenset()):
    chosen = next_upgrade(rows, have, cfg, battle_planned=planned, skip=skip)
    return chosen and (chosen.name, chosen.price)


# --- the choice ------------------------------------------------------------------------------
def test_the_order_of_the_configuration_decides_then_the_price():
    rows = [row("cannon", 10), row("builder_hall", 900), row("cannon", 5)]
    assert pick(rows) == ("builder_hall", 900)
    assert pick(rows, cfg=replace(CFG, upgrade_order=("cannon", "builder_hall"))) == ("cannon", 5)
    assert pick(rows, cfg=replace(CFG, upgrade_order=())) is None


def test_elixir_is_saved_for_the_star_laboratory_and_gold_goes_on():
    lab = row("star_laboratory", 2_000_000, resource=Paid.ELIXIR, white=False)
    mine = row("gem_mine", 10, resource=Paid.ELIXIR)
    have = Resources(gold=5000, elixir=1_000_000)
    assert pick([lab, mine], have) is None
    assert pick([lab, mine, row("cannon", 10)], have) == ("cannon", 10)
    assert pick([replace(lab, busy=True), mine], have) == ("gem_mine", 10)


def test_the_battle_machine_is_upgraded_only_when_no_battle_follows():
    rows = [row("battle_machine", resource=Paid.ELIXIR)]
    assert pick(rows, planned=True) is None
    assert pick(rows) == ("battle_machine", 1000)


@pytest.mark.parametrize(
    "bad",
    [
        {"new": True},
        {"busy": True},
        {"locked": True},
        {"level": None},
        {"white": False},
        {"price": None},
        {"resource": Paid.GEM},
        {"resource": None},
        {"price": 6_000_000},
    ],
)
def test_a_row_that_is_not_certain_is_never_chosen(bad):
    assert pick([row("cannon", **bad)]) is None


def test_reserve_and_unknown_counter():
    assert pick([row("cannon", 600)], Resources(gold=1000), replace(CFG, gold_reserve=401)) is None
    assert pick([row("cannon", 600)], Resources(gold=1000), replace(CFG, gold_reserve=400))
    assert pick([row("cannon", 600)], Resources()) is None


def test_walls_come_last_and_only_when_no_gold_job_waits():
    wall = row("wall", 100)
    assert pick([wall]) == ("wall", 100)
    assert pick([wall, row("cannon", 9_000_000, white=False)]) is None
    assert pick([wall], cfg=replace(CFG, walls=False)) is None
    assert pick([row("wall", 100, resource=Paid.ELIXIR)]) is None


@pytest.mark.parametrize(
    "unread",
    [
        row(None, 900_000, white=False),  # a building without a mask
        row("cannon", None, resource=None, white=None),
        row(None, None, resource=None, white=None),
    ],
)
def test_no_walls_while_a_row_that_may_want_gold_was_not_read(unread):
    wall, have = row("wall", 150_000), Resources(gold=800_000)
    assert pick([unread, wall], have) is None
    assert pick([replace(unread, busy=True), wall], have) == ("wall", 150_000)
    assert pick([replace(unread, new=True), wall], have) == ("wall", 150_000)


def test_an_unknown_building_for_elixir_keeps_no_wall_back():
    rows = [row(None, 900_000, resource=Paid.ELIXIR), row("wall", 100)]
    assert pick(rows) == ("wall", 100)


def test_the_laboratory_waits_for_the_first_troop_it_can_do():
    witch = row("night_witch", resource=Paid.ELIXIR, locked=True)
    giant = row("boxer_giant", 1000, resource=Paid.ELIXIR)
    bomber = row("bomber", 10, resource=Paid.ELIXIR)
    assert next_research([bomber, giant, witch], RICH, CFG) is giant
    dear = replace(giant, affordable=False)
    assert next_research([bomber, dear], RICH, CFG) is None


# --- the purchase ------------------------------------------------------------------------------
def upgrader(monkeypatch, game, **parts):
    patch_counters(monkeypatch, game)
    hand = make_hand(game, NightConfig(enabled=True, dry_run=False), **parts)
    return hand, NightUpgrader(hand, make_travel(hand))


def rich_game(**more):
    return NightGame(place="night", elixir=2_500_000, white={STAR_ROW}, **more)


def test_the_star_laboratory_is_bought_noted_and_proven(monkeypatch):
    game = rich_game()
    hand, upgrades = upgrader(monkeypatch, game)
    upgrades.run(battle_planned=True)
    assert game.bought == ["star_laboratory"]
    assert hand.result.upgrades == ["star_laboratory 7 for 2000000 elixir"]
    assert hand.memory.purchases == ("star_laboratory 7 for 2000000 elixir",)
    assert (game.place, game.view, game.elixir) == ("night", "village.jpg", 500_000)
    assert any("army_camp: must be placed" in note for note in hand.result.notes)


def test_without_a_free_builder_nothing_is_read_or_bought(monkeypatch):
    game = rich_game(builders=(0, 2))
    hand, upgrades = upgrader(monkeypatch, game)
    upgrades.run(battle_planned=False)
    assert game.bought == [] and "row" not in hand.tapper.sent and game.place == "night"


STAR = NightDialog("star_laboratory", 7, 2000000, Paid.ELIXIR, Point(604, 610), Point(976, 101))


@pytest.mark.parametrize(
    "offer",
    [
        replace(STAR, price=2000001),
        replace(STAR, price=1000000),
        replace(STAR, level=8),
        replace(STAR, name="gem_mine"),
        replace(STAR, resource=Paid.GEM),
        replace(STAR, resource=Paid.GOLD),
    ],
)
def test_a_window_that_says_something_else_is_closed(monkeypatch, offer):
    game = rich_game(offer=offer)
    hand, upgrades = upgrader(monkeypatch, game)
    upgrades.run(battle_planned=True)
    assert game.bought == [] and "buy" not in hand.tapper.sent
    assert "x_dialog" in hand.tapper.sent and hand.memory.purchases == ()
    assert game.place == "night"


def test_an_unread_window_is_saved_and_closed(monkeypatch):
    game = rich_game()
    saved = []
    hand, upgrades = upgrader(monkeypatch, game, save=lambda frame, label: saved.append(label))
    monkeypatch.setattr(
        "cocbot.night_upgrade.read_night_dialog", lambda frame: (None, "the price was not read")
    )
    upgrades.run(battle_planned=True)
    assert game.bought == [] and "night_dialog_unread" in saved
    assert any("unreadable" in note for note in hand.result.notes)


def test_a_purchase_without_effect_ends_the_trip(monkeypatch):
    game = rich_game(fault="no_effect")
    _, upgrades = upgrader(monkeypatch, game)
    with pytest.raises(NightEnd) as end:
        upgrades.run(battle_planned=True)
    assert end.value.status is NightStatus.UNVERIFIED
    assert game.bought == ["star_laboratory"]


def test_nothing_is_paid_when_it_cannot_be_noted(monkeypatch, tmp_path):
    (tmp_path / "file").write_text("x")
    game = rich_game()
    _, upgrades = upgrader(monkeypatch, game, memory=NightLog(tmp_path / "file" / "night.json"))
    with pytest.raises(NightEnd):
        upgrades.run(battle_planned=True)
    assert game.bought == []


def test_an_unknown_window_ends_the_trip(monkeypatch):
    game = rich_game(fault="strange_window")
    _, upgrades = upgrader(monkeypatch, game)
    with pytest.raises(NightEnd) as end:
        upgrades.run(battle_planned=True)
    assert end.value.status is NightStatus.UNREADABLE and game.bought == []


def lab_game(**more):
    more = {"elixir": 1_300_000, "white": {("menu_lab.png", 312)}, **more}
    return NightGame(place="night", tab="lab", **more)


def test_a_troop_is_researched_with_a_free_laboratory(monkeypatch):
    game = lab_game()
    hand, upgrades = upgrader(monkeypatch, game)
    upgrades.research()
    assert hand.result.upgrades == ["boxer_giant 10 for 1200000 elixir"]
    assert game.lab == (0, 1) and game.place == "night"
    assert hand.memory.purchases == ("boxer_giant 10 for 1200000 elixir",)
    # "Upgrade Units" was closed by its X, then the panel; nothing else was tapped there.
    sent = hand.tapper.sent
    assert sent[sent.index("buy_troop") :] == ["buy_troop", "x_troop", "x_menu"]


def refuse(monkeypatch, game, **parts):
    """The laboratory's part of a trip in which nothing may be bought; its notes."""
    hand, upgrades = upgrader(monkeypatch, game, **parts)
    upgrades.research()
    assert game.bought == [] and hand.memory.purchases == () and game.place == "night"
    assert "buy_troop" not in hand.tapper.sent and "buy" not in hand.tapper.sent
    return hand


def test_the_window_of_a_troop_with_another_level_is_closed(monkeypatch):
    # The row says bomber 11 for the same price, the window "Upgrade to level 10?".
    game = lab_game(white={("menu_lab.png", 246)})
    patch = replace(NightConfig(enabled=True, dry_run=False), lab_order=("bomber",))
    monkeypatch.setattr("test_night_upgrade.NightConfig", lambda **_: patch)
    hand = refuse(monkeypatch, game)
    assert "x_troop" in hand.tapper.sent
    assert any("the window says bomber 10" in note for note in hand.result.notes)


def test_a_window_whose_framed_row_is_another_one_is_closed(monkeypatch):
    game = lab_game(white={("menu_lab.png", 246), ("menu_lab.png", 312)})
    draw = game.draw_list
    game.draw_list = lambda frame, y: draw(frame, 275)  # the bomber: the same price
    hand = refuse(monkeypatch, game)
    assert any("another row is framed" in note for note in hand.result.notes)


def test_a_gem_on_the_button_of_a_troop_is_never_paid(monkeypatch):
    monkeypatch.setattr(
        "cocbot.night_upgrade.gem_anywhere", lambda frame, area: 0.9 if area == BUTTON else 0.0
    )
    hand = refuse(monkeypatch, lab_game())
    assert any("a gem on the button" in note for note in hand.result.notes)


def test_too_little_elixir_for_a_troop(monkeypatch):
    refuse(monkeypatch, lab_game(elixir=1_100_000))


def test_the_window_of_a_building_is_no_offer_for_a_troop(monkeypatch):
    hand = refuse(monkeypatch, lab_game(fault="other_window"))
    assert "x_dialog" in hand.tapper.sent


def test_a_troop_paid_without_effect_ends_the_trip(monkeypatch):
    game = lab_game(fault="no_effect")
    hand, upgrades = upgrader(monkeypatch, game)
    with pytest.raises(NightEnd) as end:
        upgrades.research()
    assert end.value.status is NightStatus.UNVERIFIED and game.bought == ["boxer_giant"]
    assert hand.memory.purchases == ("boxer_giant 10 for 1200000 elixir",)


def test_no_troop_while_the_star_laboratory_waits_for_elixir(monkeypatch):
    game = NightGame(place="night", elixir=1_300_000, white={("menu_lab.png", 312)})
    _, upgrades = upgrader(monkeypatch, game)
    upgrades.run(battle_planned=True)
    upgrades.research()
    assert game.bought == []


def test_elixir_is_saved_for_the_star_laboratory_also_without_a_free_builder(monkeypatch):
    def trip(**more):
        game = NightGame(
            place="night", elixir=1_300_000, builders=(0, 2),
            white={("menu_lab.png", 312)}, **more,
        )  # fmt: skip
        hand, upgrades = upgrader(monkeypatch, game)
        return game, hand, upgrades

    game, hand, upgrades = trip()
    upgrades.run(battle_planned=True)
    upgrades.research()
    assert game.bought == [] and any("saved" in note for note in hand.result.notes)
    # Its own upgrade is running: nothing is saved for.
    game, _, upgrades = trip()
    game.pages["builders"] = ["menu_busy.png"]
    upgrades.run(battle_planned=True)
    upgrades.research()
    assert game.bought == ["boxer_giant"]
    # The laboratory is busy: the list is not scrolled for nothing.
    game, _, upgrades = trip(lab=(0, 1))
    upgrades.run(battle_planned=True)
    upgrades.research()
    assert game.bought == [] and game.swipes == []


def test_walls_stop_after_five(monkeypatch):
    wall = NightDialog("wall", 5, 150000, Paid.GOLD, STAR.button, STAR.close)
    game = NightGame(place="night", gold=2_000_000, offer=wall)
    game.pages["builders"] = ["menu_1.png"]
    hand, upgrades = upgrader(monkeypatch, game)
    upgrades.run(battle_planned=True)
    assert hand.result.upgrades == ["wall 5 for 150000 gold"] * 5
    assert game.gold == 2_000_000 - 5 * 150_000
