"""A spell of the clan castle that the army has too: two cards of the same picture.

Seen on 2026-12-24 (tests/data/troop_bar/live/clan_banner_bar.png): one Rage of the army at
x 819, one of the clan castle at the right end, at x 997. ``TroopBar.slot`` names no unit
that is on two cards, so neither was cast.
"""

from dataclasses import replace
from types import SimpleNamespace

import frames
import pytest
from attack_rig import shipped_attack_layout
from siege_rig import CLAN_RAGE, RAGE, SiegeSim
from test_attack_plan import rebuilt
from test_attack_siege import attack, live_bar

from cocbot.attack_cards import army_spells
from cocbot.attack_plan import Action, Step
from cocbot.attack_spells import FOR_TROOPS, NEVER_LEFT, SpellsOnTroops
from cocbot.attack_zap import Zap
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.troop_bar import (
    CARD_PITCH,
    CardState,
    Slot,
    SlotKind,
    TroopBar,
    name_doubles,
    read_troop_bar,
    with_known_units,
)

READY, SELECTED, EMPTY = CardState.READY, CardState.SELECTED, CardState.EMPTY
RAGE_X, CLAN_X = 819, 997


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.fixture(scope="module")
def reference(layout):
    return name_doubles(read_troop_bar(live_bar(), layout))


def places(bar: TroopBar) -> dict[str, int]:
    return {unit: bar.slot(unit).rect.x for unit in (RAGE, CLAN_RAGE) if bar.slot(unit)}


def reading(reference: TroopBar, at: dict[int, dict], move: int = 0) -> TroopBar:
    """What the reader says later: both Rages by their picture, changed by place."""
    slots = []
    for slot in reference.slots:
        unit = RAGE if slot.unit == CLAN_RAGE else slot.unit
        changed = replace(slot, **{"unit": unit, **at.get(slot.rect.x, {})})
        slots.append(replace(changed, rect=replace(slot.rect, x=slot.rect.x + move)))
    return TroopBar(tuple(slots))


def test_the_right_card_gets_a_name_of_its_own(reference):
    assert places(reference) == {RAGE: RAGE_X, CLAN_RAGE: CLAN_X}
    assert army_spells(reference) == {"lightning_spell": 6, RAGE: 1, "earthquake_spell": 3}


def test_the_selected_card_of_the_clan_castle_is_read(layout):
    """Live 2026-12-24: the shadow of the clan's badge hides the left part of the white line
    on top of the card; the card was missing and its Rage never cast."""
    frame = live_bar()
    frames.put(frame, frames.data("troop_bar/live/clan_rage_selected.png"), Point(975, 630))
    bar = read_troop_bar(frame, layout)
    assert bar.clean and len(bar.slots) == 11
    last = bar.slots[-1]
    assert (last.unit, last.count, last.state, last.rect.x) == (RAGE, 1, SELECTED, CLAN_X)


def test_only_spells_on_two_cards_are_renamed(reference):
    bar = reading(reference, {})
    dragon = bar.slot("dragon")
    twice = TroopBar((dragon, replace(dragon, rect=replace(dragon.rect, x=600))))
    assert name_doubles(twice) == twice
    single = TroopBar(bar.slots[:-1])
    assert name_doubles(single) == single


NOW = {"selected": {"state": SELECTED}, "grey": {"state": EMPTY, "count": 0}, "ready": {}}
NOW["nameless"] = {**NOW["grey"], "unit": None, "kind": None}


@pytest.mark.parametrize("move", [0, CARD_PITCH], ids=["in_place", "card_added"])
@pytest.mark.parametrize("clan", NOW)
@pytest.mark.parametrize("army", NOW)
def test_both_cards_keep_their_names_in_every_later_read(reference, army, clan, move):
    named = with_known_units(
        reading(reference, {RAGE_X: NOW[army], CLAN_X: NOW[clan]}, move), reference
    )
    assert named is not None
    assert places(named) == {RAGE: RAGE_X + move, CLAN_RAGE: CLAN_X + move}
    assert named.slot(RAGE).state is NOW[army].get("state", READY)
    assert named.slot(CLAN_RAGE).state is NOW[clan].get("state", READY)


def test_a_rage_that_is_not_found_does_not_give_its_name_to_the_other(reference):
    slots = reading(reference, {}).slots
    for gone, left in ((RAGE_X, {CLAN_RAGE: CLAN_X}), (CLAN_X, {RAGE: RAGE_X})):
        bar = TroopBar(tuple(s for s in slots if s.rect.x != gone))
        assert places(with_known_units(bar, reference)) == left


def test_the_real_grey_card_of_the_army_leaves_the_other_one(layout, reference):
    frame = frames.put_state_card(live_bar(), "rage_spell_empty", RAGE_X)
    named = with_known_units(read_troop_bar(frame, layout), reference)
    assert named.slot(RAGE).state is EMPTY and named.slot(CLAN_RAGE).state is READY


def test_a_rage_added_during_the_battle_does_not_disable_the_armys(reference):
    # An army with one Rage, and the game adds a second one at the right end. Troops on
    # two cards stay without a name (test_troop_bar_added).
    alone = TroopBar(reference.slots[:-1])
    added = Slot(11, reference.slots[-1].rect, SlotKind.SPELL, RAGE, 1, READY)
    named = with_known_units(TroopBar((*alone.slots, added)), alone)
    assert places(named) == {RAGE: RAGE_X}
    assert named.slots[-1].unit is None


def with_added_rage(bar: TroopBar, place: int) -> TroopBar:
    """``bar`` after the game added a Rage as card number ``place``."""
    slots = list(bar.slots)
    x = slots[place].rect.x if place < len(slots) else slots[-1].rect.x + CARD_PITCH
    right = [replace(s, rect=replace(s.rect, x=s.rect.x + CARD_PITCH)) for s in slots[place:]]
    added = Slot(0, replace(slots[0].rect, x=x), SlotKind.SPELL, RAGE, 1, READY)
    return TroopBar((*slots[:place], added, *right))


@pytest.mark.parametrize("clan", NOW)
@pytest.mark.parametrize("army", NOW)
def test_a_third_rage_leaves_every_other_card_readable(reference, army, clan):
    now = reading(reference, {RAGE_X: NOW[army], CLAN_X: NOW[clan]})
    others = [s.unit for s in reference.slots if s.unit not in (RAGE, CLAN_RAGE)]
    for place in range(len(now.slots) + 1):
        named = with_known_units(with_added_rage(now, place), reference)
        assert named is not None, place
        assert [u for u in others if named.slot(u) is None] == [], place
    # At the right end nothing moves: both cards are still the ones they were.
    assert places(named) == {RAGE: RAGE_X, CLAN_RAGE: CLAN_X}


@pytest.mark.parametrize("state", ["grey", "nameless"])
def test_a_rage_added_after_the_only_one_is_used_up(reference, state):
    alone = TroopBar(reference.slots[:-1])
    now = reading(alone, {RAGE_X: NOW[state]})
    named = with_known_units(with_added_rage(now, len(now.slots)), alone)
    assert places(named) == {RAGE: RAGE_X}
    assert named.slot(RAGE).state is EMPTY and named.slots[-1].unit is None


# --- the plan -----------------------------------------------------------------------------


def test_a_plan_may_name_the_clan_card_of_a_spell_only():
    plan = shipped_attack_layout().plan
    first = plan.steps[0]
    rebuilt(replace(plan, steps=(first, Step("lightning_spell_clan", Action.SPELL, (1,)))))
    for step in (
        Step("dragon_clan", Action.DEPLOY, (1,)),
        Step("dragon_clan", Action.SPELL, (1,)),
        Step("rage_spell_clan", Action.DEPLOY, (1,)),
    ):
        with pytest.raises(VisionError, match="unknown unit"):
            rebuilt(replace(plan, steps=(first, step)))


def rages(sim) -> list[tuple[str, Point]]:
    return [(unit, point) for unit, point in sim.deployed if unit in (RAGE, CLAN_RAGE)]


def test_both_rages_are_cast_the_clans_on_the_town_hall(config, clock):
    sim = SiegeSim(clock)
    result = attack(config, sim, clock)
    assert sim.bad == [] and result.report.wasted == []
    assert rages(sim) == [(RAGE, Point(520, 375)), (CLAN_RAGE, Point(600, 335))]


def test_with_one_name_for_both_neither_was_cast(config, clock, monkeypatch):
    monkeypatch.setattr("cocbot.attack_battle.name_doubles", lambda bar: bar)
    sim = SiegeSim(clock)
    attack(config, sim, clock)
    assert rages(sim) == []


def test_spells_left_covers_the_clan_card(config, clock):
    layout = shipped_attack_layout()
    dragons = layout.plan.others[0]
    steps = tuple(s for s in dragons.steps if s.unit not in (RAGE, CLAN_RAGE))
    plan = replace(layout.plan, others=(replace(dragons, steps=steps),))
    sim = SiegeSim(clock)
    result = attack(config, sim, clock, replace(layout, plan=plan))
    assert result.report.deployed[RAGE] == result.report.deployed[CLAN_RAGE] == 1


def test_the_aim_gets_the_spells_of_the_army_only(config, clock):
    asked = []
    sim = SiegeSim(clock)
    attack(config, sim, clock, aim=lambda _frame, spells: asked.append(spells) or [])
    assert asked == [{"lightning_spell": 6, RAGE: 1, "earthquake_spell": 3}]
    assert len(rages(sim)) == 2


def aiming():
    """The shipped files with a dragon plan that aims Rage and Freeze at the troops."""
    layout = shipped_attack_layout()
    dragons = replace(layout.plan.others[0], aim_spells=True)
    return replace(layout, plan=replace(layout.plan, others=(dragons,)))


def test_while_no_troop_is_to_be_seen_the_spells_wait_for_the_last_step(config, clock):
    """In the last step they go to where the army should be: none stays in the bar."""
    sim = SiegeSim(clock)
    layout = aiming()
    attack(config, sim, clock, layout)
    assert sim.bad == [] and rages(sim)
    assert not {point for _, point in rages(sim)} & set(layout.battle.spells)
    # Without that last step they stay in the bar.
    early = replace(
        layout.plan.others[0],
        steps=tuple(s for s in layout.plan.others[0].steps if s.action is not Action.SPELLS_LEFT),
    )
    sim = SiegeSim(clock)
    attack(config, sim, clock, replace(layout, plan=replace(layout.plan, others=(early,))))
    assert sim.bad == [] and rages(sim) == []


def test_a_spell_goes_to_where_the_troops_are(config, clock, monkeypatch):
    seen = [(Point(500, 300), 2000), (Point(700, 250), 2000)]
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: seen[len(rages(sim)) % 2])
    sim = SiegeSim(clock)
    attack(config, sim, clock, aiming())
    assert [point for _, point in rages(sim)] == [point for point, _ in seen]


def test_troops_behind_the_buttons_get_the_spell_as_close_as_the_map_goes(
    config, clock, monkeypatch
):
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: (Point(560, 582), 2000))
    sim = SiegeSim(clock)
    attack(config, sim, clock, aiming())
    assert sim.bad == [] and rages(sim)
    assert all(540 <= point.x <= 600 and 500 < point.y < 560 for _, point in rages(sim))


def test_lightning_and_earthquake_keep_the_points_of_the_plan(config, clock, monkeypatch):
    """They work by falling on one place: aimed they went to nine places (review 25.12.)."""
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: (Point(500, 300), 2000))
    aimed, planned = SiegeSim(clock), SiegeSim(clock)
    attack(config, planned, clock)
    attack(config, aimed, clock, aiming())

    def others(sim):
        return [(u, p) for u, p in sim.deployed if u in ("lightning_spell", "earthquake_spell")]

    assert others(aimed) == others(planned) and len(others(aimed)) == 9
    assert {point for _, point in rages(aimed)} == {Point(500, 300)}


def test_the_spells_before_the_first_troop_fall_on_their_targets(config, clock):
    """No troop is out yet: aimed at the troops none of them was cast (review 25.12.)."""
    target = Point(560, 260)
    sim = SiegeSim(clock)
    zaps = [Zap("lightning_spell", target, 3), Zap("earthquake_spell", target, 1)]
    attack(config, sim, clock, aiming(), aim=lambda _frame, _spells: zaps)
    hits = [unit for unit, point in sim.deployed if point == target]
    assert hits == ["lightning_spell"] * 3 + ["earthquake_spell"]


def test_the_other_plans_do_not_look_for_troops(config, clock, monkeypatch):
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: pytest.fail("looked"))
    plan = shipped_attack_layout().plan
    aimed = [p.name for p in (plan, *plan.others) if p.aim_spells]
    assert aimed == ["electro", "riders", "dragons_high"]
    sim = SiegeSim(clock)
    attack(config, sim, clock)
    assert len(rages(sim)) == 2


def test_an_invisibility_spell_stays_in_the_bar(config, clock, monkeypatch):
    """On a fixed point it would only shield the enemy buildings there (review 25.12.)."""
    assert NEVER_LEFT == ("invisibility_spell",)
    layout = shipped_attack_layout()
    dragons = layout.plan.others[0]
    steps = tuple(s for s in dragons.steps if s.unit not in (RAGE, CLAN_RAGE))
    plan = replace(layout.plan, others=(replace(dragons, steps=steps),))
    monkeypatch.setattr("cocbot.attack_battle.NEVER_LEFT", (CLAN_RAGE,))
    sim = SiegeSim(clock)
    attack(config, sim, clock, replace(layout, plan=plan))
    assert [unit for unit, _ in rages(sim)] == [RAGE]


def test_with_aimed_spells_it_goes_to_the_own_troops_at_the_end(config, clock, monkeypatch):
    """All 63 battles of 26.12. ended with both Invisibility spells in the bar."""
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: (Point(500, 300), 2000))
    monkeypatch.setattr("cocbot.attack_battle.NEVER_LEFT", (CLAN_RAGE,))
    layout = aiming()
    plans = [
        replace(p, steps=tuple(s for s in p.steps if s.unit != CLAN_RAGE))
        for p in layout.plan.others
    ]
    sim = SiegeSim(clock)
    attack(config, sim, clock, replace(layout, plan=replace(layout.plan, others=tuple(plans))))
    assert {unit for unit, _ in rages(sim)} == {RAGE, CLAN_RAGE}
    assert "invisibility_spell" in FOR_TROOPS


@pytest.mark.parametrize(
    ("kind", "ahead"),
    [("rage_spell", (0.8, -0.6)), ("invisibility_spell", None), ("totem_spell", (2.0, -1.5))],
)
def test_how_far_a_spell_leads(monkeypatch, kind, ahead):
    asked = []

    def look(frame, before, village, taken, way):
        asked.append(way)
        return Point(500, 300), 2000

    monkeypatch.setattr("cocbot.attack_spells.spell_point", look)
    spells = SpellsOnTroops()
    spells._layout, spells._edges = shipped_attack_layout(), ["sw"]
    spells._sleep, spells._clock = lambda _: None, lambda: 0.0
    spells._sight = lambda: SimpleNamespace(frame=None)
    assert spells._army_place(kind) == (Point(500, 300), 2000)
    assert asked == [ahead]


@pytest.mark.parametrize(
    ("seconds", "hall", "at"),
    [
        (12.0, Point(600, 200), Point(302, 439)),
        (35.0, Point(600, 200), Point(368, 386)),
        (170.0, Point(600, 200), None),
        (170.0, None, None),
    ],
)
def test_a_totem_goes_ahead_without_troops_in_sight(monkeypatch, seconds, hall, at):
    """Unhurt Dragons show no health bar; the other spells wait for the troops."""
    monkeypatch.setattr("cocbot.attack_spells.spell_point", lambda *_: None)
    spells = SpellsOnTroops()
    layout = spells._layout = shipped_attack_layout()
    spells._edges, spells._started, spells._paused = ["sw"], 100.0, 20.0
    spells._sleep, spells._clock = lambda _: None, lambda: 120.0 + seconds
    spells._sight = lambda: SimpleNamespace(frame=None)
    spells.report = SimpleNamespace(hall=None if hall is None else SimpleNamespace(at=hall))
    sent = []

    def spell(unit, number):
        sent.append(spells._tapper.aimed[-1])
        return SimpleNamespace(sent=True)

    spells._tapper = SimpleNamespace(aimed=(), spell=spell)
    assert spells._spell_on_troops("totem_spell").sent
    if at is None:
        left, right = layout.battle.inner_left, layout.battle.inner_right
        # Long after the town hall: the army is in the middle.
        at = Point((left.x + right.x) // 2, left.y)
    assert sent == [at]
    assert spells._spell_on_troops("rage_spell").why == "no_troops"
    # Nothing comes after the last step: then a Rage goes the same way.
    spells._last_spells = True
    assert spells._spell_on_troops("rage_spell").sent and sent == [at, at]
