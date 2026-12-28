from dataclasses import dataclass, field, replace

import pytest
from fakes import FakeClock
from frames import SIZE, data
from night_battle_game import fight
from night_game import inside, make_hand

from cocbot import night_army
from cocbot.geometry import Point, Region
from cocbot.night_army import (
    ArmySeen,
    Edit,
    NightArmy,
    next_edit,
    pool_card,
    read_army,
)
from cocbot.night_config import NightConfig
from cocbot.night_layout import ARMY_CARDS, ARMY_RESERVE
from cocbot.night_tap import KINDS

W, G, O = "witch", "giant", "other"  # noqa: E741
SIXTH = ARMY_CARDS[5]
# Boost Heroes, Boost Army and the red bin.
NEVER = Region(525, 360, 530, 75)


def test_the_two_armies_of_the_pictures():
    witches = read_army(fight("army_witches.png"), 5)
    assert witches == ArmySeen(True, (W, W, G, W, W), W) and witches.fits
    ships = read_army(fight("army_ships.png"), 5)
    assert ships == ArmySeen(True, (O, O, G, O, O), O) and not ships.fits
    assert read_army(data("night/start.png"), 5) is None


def test_an_army_of_the_settings_may_start_as_well():
    ships = ("drop_ship", "drop_ship", "boxer_giant", "drop_ship", "drop_ship", "night_witch")
    army = read_army(fight("army_ships.png"), 5)
    assert army.names == ships[:5]
    # The reinforcement is not a night witch.
    assert not army.is_one_of([ships])
    army = replace(army, reserve=W)
    assert army.is_one_of([(), ships]) and not army.is_one_of([()])
    assert not replace(army, hero=False).is_one_of([ships])


def test_the_place_of_the_sixth_camp():
    """Shown empty while the camp is not there: with six camps that army does not fit."""
    army = read_army(fight("army_witches.png"), 6)
    assert army == ArmySeen(True, (W, W, G, W, W, None), W) and not army.fits
    assert next_edit(army) == Edit(G)


def test_six_camps_are_seen_without_a_setting():
    """The large account of 26.12.: the sixth troop shows its camp."""
    army = read_army(fight("army_six_open.png"), 5)
    assert army == ArmySeen(True, (W, W, W, W, None, O), W)
    army = read_army(fight("army_six.png"), 5)
    assert army == ArmySeen(True, (W, W, W, W, G, O), W)
    assert next_edit(army) == Edit(at=SIXTH)
    # The sixth card is taken out: only the red mark still tells of its camp.
    frame = fight("army_six.png").copy()
    frame[238:350, 713:793] = fight("army_witches.png")[238:350, 713:793]
    assert len(read_army(frame, 5).start) == 5
    frame[200:225, 145:170] = fight("army_six_open.png")[200:225, 145:170]
    assert read_army(frame, 5).start == (W, W, W, W, G, None)


@pytest.mark.parametrize("picture", ["army_ships.png", "army_six.png", "army_six_open.png"])
def test_the_troops_below_are_tapped_clear_of_their_info_button(picture):
    for name, at in ((W, Point(554, 590)), (G, Point(378, 500))):
        point = pool_card(fight(picture), name)
        assert abs(point.x - at.x) <= 12 and abs(point.y - at.y) <= 15


@pytest.mark.parametrize(
    ("start", "reserve", "edit"),
    [
        ((W, W, G, W, W), W, None),
        ((G, W, W, W, W), W, None),
        ((W, W, W, W, W), W, Edit(at=ARMY_CARDS[4])),
        ((W, W, None, W, W), W, Edit(G)),
        ((W, None, G, W, W), None, Edit(W)),
        ((W, W, G, W, W), None, Edit(W)),
        ((W, W, G, W, W), O, Edit(at=ARMY_RESERVE)),
        ((O, W, G, W, None), O, Edit(at=ARMY_CARDS[0])),
        # Six camps: a second giant.
        ((W, W, G, W, W, G), W, None),
        ((W, W, G, W, W, None), W, Edit(G)),
        ((W, W, G, W, W, W), W, Edit(at=SIXTH)),
        ((G, G, G, W, W, None), W, Edit(at=ARMY_CARDS[2])),
        ((G, G, None, W, W, W), W, Edit(W)),
        ((W, W, G, W, W, G), None, Edit(W)),
    ],
)
def test_the_next_step(start, reserve, edit):
    army = ArmySeen(True, start, reserve)
    assert next_edit(army) == edit
    assert army.fits == (edit is None)


def test_a_free_card_without_a_troop_for_it_ends_the_editing(monkeypatch):
    monkeypatch.setattr(night_army, "wanted", lambda camps: {W: 4, G: 1})
    assert next_edit(ArmySeen(True, (W, W, G, W, W, None), W)) is None
    game = ArmyGame(cards=[W, W, G, W, W, None, O])
    assert "not the wanted one" in NightArmy(six(game)).ensure()
    assert game.place == "village" and len(game.taps) == 2


def test_even_an_army_that_is_wrong_everywhere_is_put_right():
    game = ArmyGame(cards=[O, O, O, O, O, O, G])
    assert NightArmy(six(game)).ensure() == ""


def six(game):
    return make_hand(game, NightConfig(enabled=True, dry_run=False, army_camps=6))


@dataclass
class ArmyGame:
    # The starting troops, one per army camp, and the reinforcement.
    cards: list = field(default_factory=lambda: [O, O, G, O, O, O])
    hero: bool = True
    stuck: bool = False
    place: str = "start"
    clock: FakeClock = field(default_factory=FakeClock)
    taps: list = field(default_factory=list)
    size = SIZE

    @property
    def places(self):
        return (*ARMY_CARDS[: len(self.cards) - 1], ARMY_RESERVE)

    def screenshot(self):
        self.clock.sleep(0.1)
        if self.place == "start":
            return fight("start.png").copy()
        if self.place == "village":
            return data("night/village.jpg").copy()
        frame = fight("army_witches.png").copy()
        ships = fight("army_ships.png")
        for at, name in zip(self.places, self.cards, strict=True):
            box = (slice(238, 350), slice(at.x - 40, at.x + 40))
            source = {W: (fight("army_witches.png"), 298), G: (frame, 480), O: (ships, 298)}
            if name is None:
                frame[box] = fight("army_witches.png")[238:350, 713:793]
            else:
                image, x = source[name]
                frame[box] = image[238:350, x - 40 : x + 40].copy()
        if not self.hero:
            frame[235:350, 155:235] = 90
        return frame

    def tap(self, point):
        self.taps.append(point)
        assert not inside(point, NEVER)
        if self.place == "start":
            assert inside(point, KINDS["edit_army"].band)
            self.place = "army"
        elif inside(point, KINDS["x_army"].band):
            self.place = "village"  # live 24.12.: not back to "Start Attack"
        elif self.stuck:
            return
        elif point.y < 360:
            slot = next(i for i, at in enumerate(self.places) if abs(at.x + 23 - point.x) <= 9)
            self.cards[slot] = None
        else:
            name = W if abs(point.x - 554) < 30 else G
            self.cards[self.cards.index(None)] = name


def test_the_wrong_troops_are_exchanged():
    game = ArmyGame()
    assert NightArmy(make_hand(game)).ensure() == ""
    assert game.cards == [W, W, G, W, W, W] and game.place == "village"
    assert len(game.taps) == 2 + 10


def test_the_right_army_is_left_alone():
    game = ArmyGame(cards=[W, W, G, W, W, W])
    assert NightArmy(make_hand(game)).ensure() == ""
    assert len(game.taps) == 2


@pytest.mark.parametrize(
    ("before", "after", "taps"),
    [
        # The camp was just finished.
        ([W, W, G, W, W, None, W], [W, W, G, W, W, G, W], 1),
        ([O, O, G, O, O, O, O], [G, W, G, W, W, W, W], 12),
        ([W, W, G, W, W, G, W], [W, W, G, W, W, G, W], 0),
    ],
)
def test_the_army_of_six_camps(before, after, taps):
    game = ArmyGame(cards=before)
    assert NightArmy(six(game)).ensure() == ""
    assert game.cards == after and game.place == "village"
    assert len(game.taps) == 2 + taps


def test_a_sixth_card_is_no_matter_with_five_camps():
    game = ArmyGame(cards=[W, W, G, W, W, None, W])
    assert NightArmy(make_hand(game)).ensure() == ""
    assert len(game.taps) == 2


def test_six_camps_without_the_sixth_one_is_no_battle():
    game = ArmyGame(cards=[W, W, G, W, W, None, W], stuck=True)
    assert "did not work" in NightArmy(six(game)).ensure()
    assert game.place == "village"


@pytest.mark.parametrize(
    ("broken", "why"),
    [({"hero": False}, "battle machine"), ({"stuck": True}, "did not work")],
)
def test_no_battle_with_an_army_that_is_not_the_wanted_one(broken, why):
    game = ArmyGame(**broken)
    assert why in NightArmy(make_hand(game)).ensure()
    assert game.place == "village"
