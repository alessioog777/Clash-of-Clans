"""The ability of the Grand Warden on the distress of a hero (attack_early), in whole battles of
the model. The model draws no health bars: ``Heroes`` says what the reader would."""

import logging
from dataclasses import replace
from types import SimpleNamespace

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout
from conftest import logged
from fakes import FakeClock
from test_attack_plan import rebuilt

from cocbot import attack_early
from cocbot.attack import Attack, AttackStatus
from cocbot.attack_early import Distress, card_left
from cocbot.attack_plan import Action, Early, Step, parse_step
from cocbot.attack_spells import SpellsOnTroops
from cocbot.attack_tap import Sight
from cocbot.errors import VisionError
from cocbot.geometry import Region
from cocbot.state import Screen
from cocbot.troop_bar import CardState, Slot, TroopBar

X = {
    "pekka": 203,
    "dragon_duke": 390,
    "barbarian_king": 474,
    "grand_warden": 558,
    "overgrowth_spell": 652,
    "rage_spell": 745,
}
PLANNED = 36.0


def ability(early=Early.USE, **fields):
    below = (("dragon_duke", 60), ("grand_warden", 50))
    return replace(
        Step("grand_warden", Action.ABILITY, at_s=PLANNED),
        **{"early": early, "early_from_s": 18.0, "early_below": below, **fields},
    )


def steps(*more, early=Early.USE):
    return [
        Step("pekka", Action.DEPLOY, (1,), 3),
        Step("dragon_duke", Action.DEPLOY, (1,), at_s=3),
        Step("grand_warden", Action.DEPLOY, (1,), at_s=4),
        *more,
        ability(early),
    ]


class Heroes:
    """Health by unit: a function of the seconds since the first troop; -1 is a fallen hero."""

    def __init__(self, sim, monkeypatch, **shares):
        self.sim, self.shares, self.looks = sim, shares, 0
        monkeypatch.setattr(attack_early, "health", self.health)
        monkeypatch.setattr(attack_early, "fallen", self.fallen)

    def _share(self, left):
        unit = next(card.unit for card in self.sim.cards if abs(card.x - left) < 5)
        share = self.shares.get(unit, 1.0)
        return share(self.sim._battle_clock) if callable(share) else share

    def health(self, _frame, left):
        self.looks += 1
        share = self._share(left)
        return None if share == -1 else share

    def fallen(self, _frame, left):
        return self._share(left) == -1


@pytest.fixture
def messages(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return lambda name: [m for m in logged(caplog) if m.startswith(f"event={name} ")]


@pytest.fixture
def fight(config, clock, monkeypatch):
    def run(plan_steps, *, clock=clock, units=tuple(X), sim=None, battle_s=55.0, **shares):
        sim = sim or AttackSim(clock)
        sim.battle_s = battle_s
        sim.cards = [Card(unit, X[unit], *KINDS[unit]) for unit in units]
        heroes = Heroes(sim, monkeypatch, **shares)
        used = []
        tap = sim._card_tap

        def card_tap(point):
            before = len(sim.abilities)
            tap(point)
            if len(sim.abilities) > before:
                used.append((sim.abilities[-1], round(sim._battle_clock, 1)))

        sim._card_tap = card_tap
        layout = shipped_attack_layout()
        plan = replace(layout.plan, steps=tuple(plan_steps), others=(), trials=())
        result = Attack(
            config.scout,
            replace(layout, plan=plan),
            frames.shipped_scout_layout(),
            quick_classifier(),
            sim,
            sleep=sim.sleep,
            clock=clock,
            read_bar=sim.read_bar,
        ).run(0, lambda _loot: True)
        assert result.status is AttackStatus.DONE and sim.bad == []
        sim.used, sim.report, sim.heroes = used, result.report, heroes
        return sim

    return run


def after(at_s, share, before=1.0):
    return lambda seconds: share if seconds >= at_s else before


def used_at(sim):
    ((unit, at_s),) = sim.used
    assert unit == "grand_warden"
    return at_s


@pytest.mark.parametrize(
    ("hero", "share", "cause"),
    [("dragon_duke", 0.6, "dragon_duke:60"), ("grand_warden", 0.5, "grand_warden:50")],
)
def test_it_is_used_once_as_soon_as_a_hero_is_in_distress(fight, messages, hero, share, cause):
    sim = fight(steps(), **{hero: after(22, share)})
    assert 22 < used_at(sim) < 24
    assert sim.report.abilities == ["grand_warden"] and sim.report.wasted == []
    (said,) = messages("warden_early")
    assert said.endswith(f"cause={cause}") and messages("warden_would_fire") == []
    (line,) = messages("battle_report")
    assert f"warden_early={sim.report.early} warden_would_fire=-" in line
    assert sim.report.early.endswith(cause)


@pytest.mark.parametrize(
    "shares",
    [
        {},
        {"dragon_duke": 0.61, "grand_warden": 0.51},
        # Nothing can be read.
        {"dragon_duke": lambda _: None, "grand_warden": lambda _: None},
        # Another hero does not count.
        {"barbarian_king": 0.1},
    ],
)
def test_without_distress_it_is_used_at_the_time_of_the_plan(fight, messages, shares):
    sim = fight(steps(Step("barbarian_king", Action.DEPLOY, (1,), at_s=5)), **shares)
    assert PLANNED <= used_at(sim) < PLANNED + 2
    assert messages("warden_early") == [] and sim.report.early == ""


def test_not_before_the_first_second_it_may_be_used(fight):
    sim = fight(steps(), dragon_duke=0.2)
    assert 18 <= used_at(sim) < 20


def test_one_look_alone_is_not_enough(fight):
    seen = []

    def every_other_look(_seconds):
        seen.append(1)
        return 0.2 if len(seen) // 2 % 2 else 1.0

    # Two reads of the model belong to one look (fallen, health).
    assert used_at(fight(steps(), dragon_duke=every_other_look)) >= PLANNED


def test_a_duke_who_has_fallen_and_one_who_was_never_there(fight, messages):
    sim = fight(steps(), dragon_duke=after(20, -1))
    assert 20 < used_at(sim) < 22
    assert messages("warden_early")[0].endswith("cause=dragon_duke:down")


def test_a_duke_who_is_not_put_down_is_not_in_distress(fight):
    late = [step for step in steps() if step.unit != "dragon_duke"]
    assert used_at(fight(late, dragon_duke=0.1)) >= PLANNED


def test_without_a_duke_the_warden_alone_counts(fight):
    units = [unit for unit in X if unit != "dragon_duke"]
    assert used_at(fight(steps(), units=units, grand_warden=after(25, 0.3))) < 27


def test_without_a_warden_nothing_is_tapped(fight, messages):
    units = [unit for unit in X if unit != "grand_warden"]
    sim = fight(steps(), units=units, dragon_duke=0.1)
    assert sim.used == [] and messages("warden_early") == []


def test_a_warden_who_comes_late_uses_it_only_once_he_stands(fight):
    plan = steps(Step("overgrowth_spell", Action.SPELL, (1,), 2, 5))
    plan[2] = replace(plan[2], at_s=26)
    plan.sort(key=lambda step: step.at_s)
    sim = fight(plan, dragon_duke=0.1)
    assert 26 < used_at(sim) < 30
    assert "grand_warden" in [unit for unit, _ in sim.deployed]


@pytest.mark.parametrize("start", [19.6, 19.9, 20.0, 20.2, 20.4, 20.7, 21.0, 21.5])
def test_a_selected_spell_is_selected_again(fight, start):
    """The distress begins at every moment around a spell step: all spells go out."""
    spell = Step("overgrowth_spell", Action.SPELL, (1, 2), 2, 20)
    sim = fight(steps(spell), dragon_duke=after(start, 0.3))
    assert used_at(sim) < start + 3
    assert [unit for unit, _ in sim.deployed].count("overgrowth_spell") == 4
    assert sim.report.wasted == [] and sim.report.deployed["overgrowth_spell"] == 4


@pytest.mark.parametrize("start", [21.5, 21.7, 21.8, 22.0])
def test_a_change_to_another_spell_is_not_undone(fight, start):
    """The first spell still has some left and shows as selected while the tap on the second
    card takes effect: the ability waits for that."""
    first = Step("overgrowth_spell", Action.SPELL, (1, 2), 1, 20)
    second = Step("rage_spell", Action.SPELL, (1,), 1, 22)
    sim = fight(steps(first, second), dragon_duke=after(start, 0.3))
    assert used_at(sim) < start + 3 and sim.report.wasted == []
    assert sim.report.deployed["rage_spell"] == 1
    assert sim.report.deployed["overgrowth_spell"] == 2


@pytest.mark.parametrize("battle_s", [22.3, 22.6])
def test_a_use_right_before_the_end_of_the_battle_is_reported(fight, messages, battle_s):
    sim = fight(steps(), battle_s=battle_s, dragon_duke=after(22, 0.3))
    assert used_at(sim) > 22 and sim.report.abilities == []
    # The two plans of a trial are compared by it: the shadow would have said it too.
    assert sim.report.early.endswith("dragon_duke:30") and len(messages("warden_early")) == 1


@pytest.mark.parametrize(("used_in", "compared"), [(None, (1, 2)), (1, (1, 2)), (2, (2, 3))])
def test_a_spell_is_aimed_with_two_pictures_of_one_moment(monkeypatch, used_in, compared):
    """The ability goes out in the look ``used_in``: a pair with it in between is taken again."""
    asked, looks = [], []
    monkeypatch.setattr(
        "cocbot.attack_spells.spell_point",
        lambda frame, before, *_: asked.append((before, frame)),
    )
    spells = SpellsOnTroops()
    spells._layout, spells._edges = shipped_attack_layout(), ["sw"]
    spells._sleep, spells._clock = lambda _: None, lambda: 0.0

    def sight():
        looks.append(1)
        if len(looks) == used_in:
            spells._early_at = 21.0
        return SimpleNamespace(frame=len(looks))

    spells._sight = sight
    assert spells._army_place("rage_spell") == (None, 0)
    assert asked == [compared]


def test_a_tap_the_game_ignores_is_left_to_the_plan(fight, clock, messages):
    sim = AttackSim(clock)

    def low(seconds):
        if seconds >= 22 and not dropped:
            dropped.append(1)
            sim.drop.append("card")
        return 0.3 if seconds >= 22 else 1.0

    dropped = []
    sim = fight(steps(), sim=sim, dragon_duke=low)
    assert used_at(sim) >= PLANNED and sim.report.abilities == ["grand_warden"]
    # Said all the same: "electro" would have logged this battle too.
    assert len(messages("warden_early")) == 1 and sim.report.early.endswith("dragon_duke:30")
    assert sim.report.wasted == ["ability grand_warden"]


def test_the_shadow_and_off_tap_the_same(fight, messages):
    spell = Step("overgrowth_spell", Action.SPELL, (1, 2), 2, 20)
    seen = []
    for early in (Early.OFF, Early.SHADOW):
        # Off is a step as it was before: none of the fields.
        plan = steps(spell, early=early)
        if early is Early.OFF:
            plan[-1] = Step("grand_warden", Action.ABILITY, at_s=PLANNED)
        sim = fight(plan, clock=FakeClock(), dragon_duke=after(20.5, 0.3))
        assert used_at(sim) >= PLANNED
        seen.append((sim.taps, sim.used, sim.screenshots, sim.deployed))
        assert (sim.heroes.looks == 0) is (early is Early.OFF)
    assert seen[0] == seen[1]
    (said,) = messages("warden_would_fire")
    assert said.endswith("cause=dragon_duke:30") and messages("warden_early") == []
    reports = messages("battle_report")
    assert reports[0].endswith("warden_early=- warden_would_fire=-")
    assert reports[1].endswith(f"warden_early=- warden_would_fire={sim.report.would_fire}")
    assert sim.report.would_fire


# --- the fields of the plan file ----------------------------------------------------------

STEP = {"unit": "grand_warden", "action": "ability", "at_s": 36}
FIELDS = {"early": "use", "early_from_s": 18, "early_below": {"dragon_duke": 60}}


def test_the_fields_of_a_step_are_optional():
    plain = parse_step(STEP, "step 1")
    assert plain == Step("grand_warden", Action.ABILITY, at_s=36.0)
    assert plain.early is Early.OFF and plain.early_below == ()
    full = parse_step(STEP | FIELDS, "step 1")
    assert full == ability(early_below=(("dragon_duke", 60),))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"early": "now"}, "early must be one of off, shadow, use"),
        ({"early": 1}, "early must be one of"),
        ({"early_from_s": 36}, "early_from_s must be a number from 0 to below at_s"),
        ({"early_from_s": True}, "early_from_s must be a number"),
        ({"early_from_s": -1}, "early_from_s must be a number"),
        ({"early_below": {}}, "needs one or more heroes"),
        ({"early_below": 60}, "early_below"),
        ({"early_below": {"dragon_duke": 100}}, "dragon_duke"),
        ({"early_below": {"dragon_duke": 0.6}}, "dragon_duke"),
        ({"early_below": {"Dragon Duke": 60}}, "early_below"),
        ({"action": "deploy", "points": [1]}, "belong together, to an ability"),
        ({"early_below": None}, "belong together, to an ability"),
    ],
)
def test_wrong_fields_are_refused(change, message):
    table = {key: value for key, value in (STEP | FIELDS | change).items() if value is not None}
    with pytest.raises(VisionError, match=message):
        parse_step(table, "step 1")


def test_a_hero_the_troop_bar_does_not_know_is_refused():
    plan = replace(
        shipped_attack_layout().plan, steps=tuple(steps()[:3]) + (ability(early_below=(("x", 1),)),)
    )
    with pytest.raises(VisionError, match="unknown unit 'x'"):
        rebuilt(plan)


def test_only_the_plans_of_the_large_account_watch_and_only_to_log():
    plan = shipped_attack_layout().plan
    found = [(one.name, step) for one in (plan, *plan.others) for step in one.steps]
    assert [(name, step) for name, step in found if step.early is not Early.OFF] == [
        ("electro", ability(Early.SHADOW)),
        ("dragons_high", ability(Early.SHADOW)),
    ]


# --- the place of a card ------------------------------------------------------------------


def bar(**places):
    kinds = {unit: KINDS[unit][0] for unit in KINDS}
    return TroopBar(
        tuple(
            Slot(i, Region(x, 641, 77, 103), kinds[unit], unit, None, CardState.DEPLOYED)
            for i, (unit, x) in enumerate(sorted(places.items(), key=lambda one: one[1]), 1)
        )
    )


BEFORE = bar(pekka=203, dragon_duke=390, barbarian_king=474, grand_warden=558)


@pytest.mark.parametrize(
    ("now", "left"),
    [
        ({"dragon_duke": 474}, 474),
        # Not found: as far as the cards beside it have moved.
        ({"pekka": 203, "barbarian_king": 474}, 390),
        ({"pekka": 287, "barbarian_king": 558}, 474),
        # A card came in on one of its sides: which one is not known.
        ({"pekka": 203, "barbarian_king": 558}, None),
        ({"barbarian_king": 558}, None),
        ({"barbarian_king": 474}, 390),
        ({}, None),
    ],
)
def test_the_place_of_a_card(now, left):
    assert card_left(bar(**now), BEFORE, "dragon_duke") == left


def test_a_hero_who_is_not_in_the_bar_has_no_place():
    assert card_left(BEFORE, BEFORE, "archer_queen") is None


def test_a_look_without_a_bar_ends_the_row(monkeypatch):
    monkeypatch.setattr(attack_early, "health", lambda *_: 0.3)
    monkeypatch.setattr(attack_early, "fallen", lambda *_: False)
    watch = Distress(ability())

    def look(now, seconds=20.0):
        return watch.cause(Sight(None, seconds, Screen.BATTLE, True, now), BEFORE, seconds)

    assert look(BEFORE, 17.0) == "" and look(BEFORE, 17.9) == ""
    assert look(BEFORE) == "" and look(None) == "" and look(BEFORE) == ""
    assert look(BEFORE) == "dragon_duke:30"
