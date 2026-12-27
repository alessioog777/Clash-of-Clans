"""Spells for the own troops on a 16:9 screen: the health bars after the picture was scaled, and
where a spell goes when the army is not to be seen (``attack_troops``, ``attack_spells``).

The crops (tests/data/battle/troops/wide_*.png) are cut from the captured 1607x904 pictures of
three battles of 27.12.2026, in which spells were left over; each is put on plain grass where it
was taken and becomes the frame the way the bot does it."""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from attack_rig import shipped_attack_layout
from frames import DATA_DIR

from cocbot import scaled
from cocbot.attack_spells import KNOWN_S, LATE_S, WORKS_S, SpellsOnTroops
from cocbot.attack_troops import APART, AREA_X, AREA_Y, own_bars, spell_point
from cocbot.geometry import Frame, Point, Size
from cocbot.images import read_image
from cocbot.wide_layouts import BATTLE
from cocbot.wide_view import View

SURFACE = Size(1607, 904)
VILLAGE = (Point(600, 355), 435, 326)
# The top left corner of each crop in the captured picture.
CORNERS = {
    "dragons": (429, 251),
    "raging": (375, 164),
    "spent": (991, 238),
    "trees": (1379, 238),
    "lightning": (676, 301),
}
# The bars of the own troops in the frame, seen by eye.
BARS = {
    "dragons": [(339, 246), (330, 260), (351, 276), (360, 281), (394, 305), (347, 365)],
    "raging": [(295, 177), (361, 209), (370, 232)],
    "spent": [(766, 232)],
}


def frame_with(name: str, down: int = 0) -> Frame:
    """The frame of a picture with the crop, ``down`` captured pixels lower than it was."""
    picture = np.full((SURFACE.height, SURFACE.width, 3), (60, 110, 70), np.uint8)
    if name:
        crop = read_image(DATA_DIR / "battle" / "troops" / f"wide_{name}.png")
        assert crop is not None
        x, y = CORNERS[name][0], CORNERS[name][1] + down
        picture[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return View(BATTLE, SURFACE).frame(picture)


def found(frame: Frame, bars: list[tuple[int, int]], down: float = 0.0) -> int:
    seen = own_bars(frame)
    return sum(any(abs(p.x - x) <= 4 and abs(p.y - y - down) <= 2 for p in seen) for x, y in bars)


@pytest.mark.parametrize("name", BARS)
def test_the_bars_of_the_own_troops_are_seen(name):
    with scaled.reading_wide():
        assert found(frame_with(name), BARS[name]) == len(BARS[name])


def test_they_are_seen_wherever_the_rows_fall():
    """Scaling mixes other rows at every height: at least four of the six bars at any."""
    with scaled.reading_wide():
        for down in range(4):
            assert found(frame_with("dragons", down), BARS["dragons"], down * 0.747) >= 4, down


@pytest.mark.parametrize("name", ["", "trees", "lightning"])
def test_grass_trees_and_a_lightning_are_no_troops(name):
    with scaled.reading_wide():
        for down in range(4):
            frame = frame_with(name, down)
            assert spell_point(frame, frame, VILLAGE, []) is None
            assert own_bars(frame) == []


def test_a_troop_that_stands_still_gets_its_spell():
    """Nothing moves between the two looks: only the bar tells. Until 27.12. nothing was seen."""
    frame = frame_with("spent")
    assert spell_point(frame, frame, VILLAGE, []) is None  # read as a picture of 16:10
    with scaled.reading_wide():
        place = spell_point(frame, frame, VILLAGE, [])
    assert place is not None
    assert abs(place[0].x - 766) <= 88 and abs(place[0].y - 290) <= 66


# -- no troop in sight ------------------------------------------------------------------------


class Battle(SpellsOnTroops):
    """``seen``: what each look shows, then nothing more."""

    def __init__(self, monkeypatch, seen=(), at: float = 30.0) -> None:
        self.now, self.sent, self.seen, self.looks = at, [], list(seen), 0
        self._layout, self._edges = shipped_attack_layout(), ["sw"]
        self._started, self._paused = 0.0, 0.0
        self._sleep, self._clock = self.wait, lambda: self.now
        self._sight = lambda: SimpleNamespace(frame=None)
        self.report = SimpleNamespace(hall=None)
        self._tapper = SimpleNamespace(aimed=(), spell=self.spell)
        monkeypatch.setattr("cocbot.attack_spells.spell_point", self.look)

    def wait(self, seconds: float) -> None:
        self.now += seconds

    def look(self, *_):
        self.looks += 1
        return self.seen.pop(0) if self.seen else None

    def spell(self, unit, number):
        self.sent.append(self._tapper.aimed[-1])
        return SimpleNamespace(sent=True)


ARMY = (Point(500, 300), 900)


def test_a_spell_goes_to_where_the_army_was_seen_last(monkeypatch):
    battle = Battle(monkeypatch, [ARMY])
    assert battle._spell_on_troops("rage_spell").sent
    assert battle._spell_on_troops("freeze_spell").sent
    assert battle.sent == [ARMY[0], ARMY[0]] and battle.looks == 4


def apart(places: list[Point]) -> bool:
    """Whether no spell lies on another one."""
    pairs = [(a, b) for i, a in enumerate(places) for b in places[:i]]
    return all(math.hypot((a.x - b.x) / AREA_X, (a.y - b.y) / AREA_Y) >= APART for a, b in pairs)


def test_an_army_hidden_under_a_rage_keeps_the_next_one_in_the_bar(monkeypatch):
    """Under a Rage that works no troop is looked for: nothing seen there is no army gone."""
    battle = Battle(monkeypatch, [ARMY, None, None, None, (Point(600, 250), 1200)])
    assert battle._spell_on_troops("rage_spell").sent
    assert battle._spell_on_troops("rage_spell_clan").why == "no_troops"
    # It comes out of the first one: the next look finds it.
    assert battle._spell_on_troops("rage_spell_clan").sent
    assert battle.sent == [ARMY[0], Point(600, 250)]


def test_it_goes_to_the_known_place_once_the_first_one_is_over(monkeypatch):
    battle = Battle(monkeypatch, [ARMY])
    battle._spell_on_troops("rage_spell")
    battle.now += WORKS_S
    assert battle._spell_on_troops("rage_spell").sent
    assert battle.sent == [ARMY[0], ARMY[0]]


@pytest.mark.parametrize("at", [30.0, LATE_S])
def test_the_last_rages_do_not_fall_on_one_that_still_works(monkeypatch, at):
    battle = Battle(monkeypatch, [ARMY], at)
    battle._last_spells = True
    for _ in range(4):
        assert battle._spell_on_troops("rage_spell").sent
    # One spell further on the way of the army from the lower left edge, and one more.
    assert battle.sent[:3] == [ARMY[0], Point(610, 218), Point(720, 135)]
    assert battle.now - battle._spells_out[0][2] < WORKS_S and apart(battle.sent)


def test_the_last_rages_stay_in_the_village(monkeypatch):
    """The places of a battle of 27.12. that ended with three Rages in the bar: further on the
    way of the army there is no village any more."""
    battle = Battle(monkeypatch, [(Point(676, 250), 1368), (Point(812, 226), 725)], LATE_S)
    for _ in range(2):
        assert battle._spell_on_troops("rage_spell").sent
    assert battle._spell_on_troops("rage_spell").why == "no_troops"
    battle._last_spells = True
    for _ in range(2):
        assert battle._spell_on_troops("rage_spell").sent
    assert Point(922, 144) not in battle.sent and len(battle.sent) == 4 and apart(battle.sent)
    # No free place is left: beside the first one, which ends first, then on the second.
    for _ in range(2):
        assert battle._spell_on_troops("rage_spell").sent
    assert battle.now - battle._spells_out[1][2] < WORKS_S
    assert battle.sent[4:] == [Point(702, 308), battle.sent[1]]


def test_an_old_place_is_none(monkeypatch):
    battle = Battle(monkeypatch, [ARMY])
    battle._spell_on_troops("rage_spell")
    battle.now += KNOWN_S
    assert battle._spell_on_troops("rage_spell").why == "no_troops"
    battle._last_spells = True
    assert battle._spell_on_troops("rage_spell").sent


def test_late_in_the_battle_the_first_place_counts(monkeypatch):
    """Spells were left over on 27.12.: up to three looks for each while the army died."""
    few = (Point(500, 300), 400)
    early, late = Battle(monkeypatch, [few] * 9), None
    early._spell_on_troops("rage_spell")
    assert early.looks == 3
    late = Battle(monkeypatch, [few], LATE_S)
    assert late._spell_on_troops("rage_spell").sent and late.looks == 1
    late._last_spells = True
    # Two looks show nothing, and from then on one is enough for every spell.
    for looks in (3, 4, 5):
        assert late._spell_on_troops("freeze_spell").sent and late.looks == looks
