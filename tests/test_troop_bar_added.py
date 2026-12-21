"""A card the game adds to the troop bar during a battle.

The first live battle with the dragon army (2026-12-21) showed a new red card "x2" (level
3, a white dragon-like unit; probably the troops of the clan castle, after the Wall
Wrecker was deployed) in front of the Balloons, and every card one card further right.
The plan tapped the cards where they had been: the Balloons were never deployed, two
spells hit the wrong cards, the Lightning spells were never cast.

tests/data/troop_bar/live: the bar of that battle near its end (dragons_card_added.png,
the frame from x 100, y 630) and the red card alone (red_x2.png, from x 118, y 634).
"""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout
from attack_tap_rig import enemy

from cocbot.attack import Attack, AttackStatus
from cocbot.geometry import Point
from cocbot.troop_bar import (
    CARD_PITCH,
    CardState,
    SlotKind,
    TroopBar,
    read_troop_bar,
    with_known_units,
)

LIVE_BAR = "troop_bar/live/dragons_card_added.png"
LIVE_BAR_AT = Point(100, 630)
RED_CARD = "troop_bar/live/red_x2.png"
RED_CARD_AT = Point(118, 634)
EMPTY, READY = CardState.EMPTY, CardState.READY


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.fixture(scope="module")
def reference(layout):
    """The untouched dragon army, as the battle started with it."""
    cards = [(frames.dragon_card(unit), x) for unit, x in frames.DRAGON_ARMY]
    bar = read_troop_bar(frames.bar_frame(0, cards), layout)
    assert bar is not None and bar.complete and len(bar.slots) == 10
    return bar


def at(unit: str) -> int:
    return dict(frames.DRAGON_ARMY)[unit]


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def ended(logs) -> list[str]:
    return [r.getMessage() for r in logs.records if "event=attack_step_ended" in r.getMessage()]


def attack(config, sim, clock):
    return Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    ).run(0, lambda _loot: True)


# --- real crops -----------------------------------------------------------------------


def test_the_live_bar_is_read_where_the_cards_are_now(layout, reference):
    frame = enemy("surrender").copy()
    frames.put(frame, frames.data(LIVE_BAR), LIVE_BAR_AT)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean
    named = with_known_units(bar, reference)
    assert named is not None
    seen = {slot.unit: (slot.state, slot.count, slot.rect.x) for slot in named.slots}
    # Every card the reader finds lies one card right of where the battle started; the
    # heroes (grey: down) and the red card are not found at all.
    assert {unit: (state, count) for unit, (state, count, _) in seen.items()} == {
        "balloon": (READY, 7),
        "dragon": (EMPTY, 0),
        "baby_dragon": (EMPTY, 0),
        "wall_wrecker": (EMPTY, None),
        "lightning_spell": (READY, 6),
        "rage_spell": (EMPTY, 0),
        "earthquake_spell": (EMPTY, 0),
    }
    for unit, (_, _, x) in seen.items():
        assert abs(x - at(unit) - CARD_PITCH) <= 3, unit
    # Without the shift, the read Balloons where the Dragons were contradict the start.
    assert named.slot("balloon").rect.x != reference.slot("balloon").rect.x


def test_every_unit_is_found_at_its_new_place_behind_the_red_card(layout, reference):
    cards = [(frames.dragon_card(unit), x + CARD_PITCH) for unit, x in frames.DRAGON_ARMY]
    frame = frames.bar_frame(3, cards, battle=True)
    frames.put(frame, frames.data(RED_CARD), RED_CARD_AT)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean
    # The red card has no card of a known shape: it is not found, and nothing else moves.
    assert [(slot.unit, slot.rect.x) for slot in bar.slots] == [
        (unit, x + CARD_PITCH) for unit, x in frames.DRAGON_ARMY
    ]
    assert with_known_units(bar, reference) == bar


# --- a whole attack in which the game adds a card -------------------------------------

ADDED = "added_card"


class AddingSim(AttackSim):
    """The dragon army; once ``after`` is deployed the game puts a card in front of the
    bar and every card moves one card to the right. ``visible``: the reader finds the
    new card (with nothing known about it); else it misses it, as the live one.
    ``blind``: per unit, how many reads miss its count."""

    def __init__(self, clock, after: str, visible: bool, blind: dict[str, int] | None = None):
        super().__init__(clock)
        self.cards = [Card(unit, x, *KINDS[unit]) for unit, x in frames.DRAGON_ARMY]
        self._after = after
        self._visible = visible
        self.blind = dict(blind or {})
        self.added = False

    def _map_tap(self, point: Point) -> None:
        super()._map_tap(point)
        if not self.added and any(unit == self._after for unit, _ in self.deployed):
            self.added = True
            for card in self.cards:
                card.x += CARD_PITCH
            self.cards.insert(0, Card(ADDED, at("balloon"), SlotKind.TROOP, 2))
            self._changed()

    def _bar_now(self) -> TroopBar:
        slots = []
        for slot in super()._bar_now().slots:
            if slot.unit == ADDED:
                if not self._visible:
                    continue
                slot = replace(slot, kind=None, unit=None, count=None)
            slots.append(replace(slot, index=len(slots) + 1))
        return TroopBar(tuple(slots))

    def read_bar(self, frame):
        bar = super().read_bar(frame)
        if bar is None or not self.blind:
            return bar
        slots = []
        for slot in bar.slots:
            if self.blind.get(slot.unit, 0) > 0 and slot.count:
                self.blind[slot.unit] -= 1
                slot = replace(slot, count=None)
            slots.append(slot)
        return replace(bar, slots=tuple(slots))


ALL = {
    "dragon": 11,
    "baby_dragon": 2,
    "barbarian_king": 1,
    "grand_warden": 1,
    "minion_prince": 1,
    "wall_wrecker": 1,
    "balloon": 8,
    "rage_spell": 1,
    "earthquake_spell": 3,
    "lightning_spell": 6,
}


@pytest.mark.parametrize("visible", [False, True], ids=["missed", "found"])
@pytest.mark.parametrize("after", ["wall_wrecker", "dragon"])
def test_a_card_added_during_the_battle_moves_every_tap(config, clock, logs, after, visible):
    sim = AddingSim(clock, after, visible)
    result = attack(config, sim, clock)
    assert sim.added
    assert result.status is AttackStatus.DONE and sim.bad == [] and result.report.wasted == []
    # Every Balloon and every spell is used; the added card is never tapped.
    assert result.report.deployed == ALL
    assert ADDED not in {unit for unit, _ in sim.deployed}
    assert sim.card(ADDED).state is READY and sim.card(ADDED).count == 2
    assert sim.abilities == ["barbarian_king", "grand_warden"]
    assert not any("not_readable" in e for e in ended(logs))


def test_a_count_that_is_not_read_does_not_end_the_step(config, clock, logs):
    # Right after the shift the count of the Balloons and the Lightning spells is not read
    # a few times: the steps go on, nothing is called "nothing_left" too early.
    sim = AddingSim(clock, "wall_wrecker", False, blind={"balloon": 4, "lightning_spell": 4})
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert result.report.deployed == ALL
    assert not any("not_readable" in e for e in ended(logs))
    assert sim.blind == {"balloon": 0, "lightning_spell": 0}
