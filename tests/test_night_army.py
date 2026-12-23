from dataclasses import dataclass, field

import pytest
from fakes import FakeClock
from frames import SIZE, data
from night_battle_game import fight
from night_game import inside, make_hand

from cocbot.geometry import Point, Region
from cocbot.night_army import (
    ArmySeen,
    Edit,
    NightArmy,
    next_edit,
    pool_card,
    read_army,
)
from cocbot.night_layout import ARMY_CARDS, ARMY_RESERVE
from cocbot.night_tap import KINDS

W, G, O = "witch", "giant", "other"  # noqa: E741
CARDS = (*ARMY_CARDS, ARMY_RESERVE)
# Boost Heroes, Boost Army and the red bin.
NEVER = Region(525, 360, 530, 75)


def test_the_two_armies_of_the_pictures():
    witches = read_army(fight("army_witches.png"))
    assert witches == ArmySeen(True, (W, W, G, W, W), W) and witches.fits
    ships = read_army(fight("army_ships.png"))
    assert ships == ArmySeen(True, (O, O, G, O, O), O) and not ships.fits
    assert read_army(data("night/start.png")) is None


def test_the_troops_below():
    for name, at in ((W, Point(554, 580)), (G, Point(378, 490))):
        point = pool_card(fight("army_ships.png"), name)
        assert abs(point.x - at.x) <= 12 and abs(point.y - at.y) <= 25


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
    ],
)
def test_the_next_step(start, reserve, edit):
    assert next_edit(ArmySeen(True, start, reserve)) == edit


@dataclass
class ArmyGame:
    cards: list = field(default_factory=lambda: [O, O, G, O, O, O])
    hero: bool = True
    stuck: bool = False
    place: str = "start"
    clock: FakeClock = field(default_factory=FakeClock)
    taps: list = field(default_factory=list)
    size = SIZE

    def screenshot(self):
        self.clock.sleep(0.1)
        if self.place == "start":
            return fight("start.png").copy()
        if self.place == "village":
            return data("night/village.jpg").copy()
        frame = fight("army_witches.png").copy()
        ships = fight("army_ships.png")
        for at, name in zip(CARDS, self.cards, strict=True):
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
            slot = next(i for i, at in enumerate(CARDS) if abs(at.x + 23 - point.x) <= 9)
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
    ("broken", "why"),
    [({"hero": False}, "battle machine"), ({"stuck": True}, "did not work")],
)
def test_no_battle_with_an_army_that_is_not_the_wanted_one(broken, why):
    game = ArmyGame(**broken)
    assert why in NightArmy(make_hand(game)).ensure()
    assert game.place == "village"
