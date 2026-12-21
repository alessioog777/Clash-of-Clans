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
    Slot,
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
DEPLOYED = CardState.DEPLOYED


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


# --- what the cards read after the shift -------------------------------------------


def shifted(reference: TroopBar, read: dict[str, tuple]) -> list[Slot]:
    """The cards of ``reference`` one card to the right; per unit (unit read, count,
    state); a unit not in ``read`` reads nothing (a grey or deployed card)."""
    slots = []
    for card in reference.slots:
        unit, count, state = read.get(
            card.unit, (None, 0 if card.counted else None, EMPTY if card.counted else DEPLOYED)
        )
        rect = replace(card.rect, x=card.rect.x + CARD_PITCH)
        slots.append(replace(card, rect=rect, unit=unit, count=count, state=state))
    return slots


def added(reference: TroopBar, unit: str, kind: SlotKind, read: str | None) -> Slot:
    """A READY card "x2" where ``unit`` was at the start, reading ``read``."""
    card = reference.slot(unit)
    return Slot(0, card.rect, kind, read, 2 if kind is SlotKind.TROOP else None, READY)


SPELLS = {s: (s, 3, READY) for s in ("lightning_spell", "rage_spell", "earthquake_spell")}


@pytest.mark.parametrize("dragons_read", [True, False], ids=["dragons", "no_dragons"])
def test_an_added_ready_card_never_gets_a_unit_of_the_army(reference, dragons_read):
    # The added card and the Balloons are READY, but neither picture was read this time.
    read = {"balloon": (None, 7, READY), **SPELLS}
    if dragons_read:
        read |= {"dragon": ("dragon", 0, EMPTY), "baby_dragon": ("baby_dragon", 0, EMPTY)}
    front = added(reference, "balloon", SlotKind.TROOP, None)
    named = with_known_units(TroopBar((front, *shifted(reference, read))), reference)
    assert named is not None
    units = {slot.rect.x: slot.unit for slot in named.slots}
    assert units[at("balloon")] is None
    assert units[at("balloon") + CARD_PITCH] is None
    assert named.slot("balloon") is None
    for unit in ("dragon", "baby_dragon", "barbarian_king", "lightning_spell"):
        assert named.slot(unit).rect.x == at(unit) + CARD_PITCH, unit


def test_an_added_ready_hero_card_does_not_take_the_name_of_a_hero(reference):
    # A card in front of the heroes (on the field, their pictures not read): the Wall
    # Wrecker and the troops stay, the heroes and the spells move one card.
    read = {u: (u, 3, READY) for u in ("balloon", "dragon", "baby_dragon")} | SPELLS
    read["wall_wrecker"] = ("wall_wrecker", None, READY)
    slots = shifted(reference, read)
    slots[:4] = [replace(slot, rect=reference.slots[i].rect) for i, slot in enumerate(slots[:4])]
    slots.insert(4, added(reference, "barbarian_king", SlotKind.HERO, None))
    named = with_known_units(TroopBar(tuple(slots)), reference)
    assert named is not None
    assert named.slots[4].unit is None
    for unit in ("barbarian_king", "minion_prince", "grand_warden"):
        assert named.slot(unit).rect.x == at(unit) + CARD_PITCH, unit


def test_an_added_card_of_a_unit_of_the_army_leaves_the_bar_readable(reference):
    # Clan castle Balloons in front: "balloon" is on two cards and names neither, every
    # other card is still found at its new place.
    read = {u: (u, 3, READY) for u in ("balloon", "dragon", "baby_dragon")} | SPELLS
    front = added(reference, "balloon", SlotKind.TROOP, "balloon")
    named = with_known_units(TroopBar((front, *shifted(reference, read))), reference)
    assert named is not None
    assert named.slot("balloon") is None
    for unit, x in frames.DRAGON_ARMY[1:]:
        assert named.slot(unit).rect.x == x + CARD_PITCH, unit


# --- a whole attack in which the game adds a card -------------------------------------

ADDED = "added_card"


class AddingSim(AttackSim):
    """The dragon army; once ``after`` is deployed the game puts a card in front of the
    bar and every card moves one card to the right. ``visible``: the reader finds the
    new card (with nothing known about it, or with ``counted`` its kind and count but
    not its unit); else it misses it, as the live one.
    ``blind``: per unit, how many reads miss its count; ``nameless``: per unit, how
    many reads after the shift miss its picture."""

    def __init__(
        self,
        clock,
        after: str,
        visible: bool,
        blind: dict[str, int] | None = None,
        nameless: dict[str, int] | None = None,
        counted: bool = False,
    ):
        super().__init__(clock)
        self.cards = [Card(unit, x, *KINDS[unit]) for unit, x in frames.DRAGON_ARMY]
        self._after = after
        self._visible = visible
        self.blind = dict(blind or {})
        self.nameless = dict(nameless or {})
        self._counted = counted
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
                slot = replace(slot, unit=None)
                if not self._counted:
                    slot = replace(slot, kind=None, count=None)
            slots.append(replace(slot, index=len(slots) + 1))
        return TroopBar(tuple(slots))

    def read_bar(self, frame):
        bar = super().read_bar(frame)
        if bar is None or not (self.blind or self.nameless):
            return bar
        slots = []
        for slot in bar.slots:
            if self.blind.get(slot.unit, 0) > 0 and slot.count:
                self.blind[slot.unit] -= 1
                slot = replace(slot, count=None)
            if self.added and self.nameless.get(slot.unit, 0) > 0:
                self.nameless[slot.unit] -= 1
                slot = replace(slot, unit=None)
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
    assert sim.abilities == ["barbarian_king", "minion_prince", "grand_warden"]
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


@pytest.mark.parametrize("reads", [3, 1000])
def test_a_balloon_card_not_read_never_sends_the_added_card(config, clock, logs, reads):
    # The added card is found as a READY troop card "x2" with no unit, and the picture of
    # the Balloons is not read for a few reads after the shift (or never again): the
    # added card is never named "balloon" and never tapped.
    sim = AddingSim(clock, "wall_wrecker", True, nameless={"balloon": reads}, counted=True)
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert ADDED not in {unit for unit, _ in sim.deployed}
    assert sim.card(ADDED).state is READY and sim.card(ADDED).count == 2
    if reads > 100:
        assert {u: n for u, n in result.report.deployed.items() if u != "balloon"} == {
            u: n for u, n in ALL.items() if u != "balloon"
        }
        assert "event=attack_step_ended unit=balloon why=not_readable" in ended(logs)
    else:
        assert result.report.deployed == ALL
        assert sim.nameless == {"balloon": 0}
