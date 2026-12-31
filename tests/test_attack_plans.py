"""Several plans in one plan file: which one a battle plays, and the dragon plan played
through the model of a whole attack (tests/attack_rig.py)."""

import logging
from dataclasses import replace
from pathlib import Path

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout
from test_attack_plan import rebuilt

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_plan import (
    ANY_SPELL,
    Action,
    Step,
    choose_plan,
    edge_first,
    load_attack_plan,
)
from cocbot.errors import VisionError
from cocbot.siege_look import CHOICES
from cocbot.troop_bar import CardState

PLAN_TOML = frames.REPO_ROOT / "config" / "attack_plan.toml"
PEKKA_UNITS = [unit for unit, _ in frames.ARMY]
DRAGON_UNITS = [unit for unit, _ in frames.DRAGON_ARMY]
HEAD = """
edges = ["sw", "se"]
[timing]
poll_interval_s = 0.2
tap_min_interval_s = 0.3
effect_timeout_s = 2.0
zoom_settle_s = 4.0
popup_timeout_s = 60
battle_timeout_s = 300
home_timeout_s = 60
[[step]]
unit = "pekka"
action = "deploy"
points = [1]
"""
WHEN = 'when = ["dragon"]'
DRAGONS = """
[[plan]]
name = "dragons"
when = ["dragon"]
  [[plan.step]]
  unit = "dragon"
  action = "deploy"
  points = [1, 2]
"""


def load_text(tmp_path: Path, text: str):
    path = tmp_path / "attack_plan.toml"
    path.write_text(text, encoding="utf-8")
    return load_attack_plan(path)


# --- the file -----------------------------------------------------------------------------


def test_a_file_without_further_plans_is_one_default_plan(tmp_path):
    plan = load_text(tmp_path, HEAD)
    assert (plan.name, plan.when, plan.others) == ("default", (), ())
    assert choose_plan(plan, DRAGON_UNITS) is plan


def test_further_plans_share_the_edges_and_the_timing(tmp_path):
    plan = load_text(tmp_path, 'name = "pekka"\n' + HEAD + DRAGONS)
    (dragons,) = plan.others
    assert (plan.name, dragons.name, dragons.when) == ("pekka", "dragons", ("dragon",))
    assert (dragons.edges, dragons.timing) == (plan.edges, plan.timing)
    assert dragons.steps == (Step("dragon", Action.DEPLOY, (1, 2)),)
    assert dragons.others == ()
    moved = edge_first(plan, "se")
    assert moved.edges == moved.others[0].edges == ("se", "sw")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (DRAGONS.replace('name = "dragons"', 'name = "default"'), "a name of its own"),
        (DRAGONS.replace('when = ["dragon"]', "when = []"), "when: needs one or more"),
        (DRAGONS.replace('when = ["dragon"]', 'when = ["Dragon"]'), "must be a unit name"),
        (DRAGONS.replace('when = ["dragon"]', 'when = ["dragon", "dragon"]'), "each once"),
        (DRAGONS.replace('when = ["dragon"]\n', ""), "missing key 'when'"),
        (DRAGONS.replace(WHEN, WHEN + '\nunless = "pekka"'), "unless: needs a list"),
        (DRAGONS.replace(WHEN, WHEN + '\nunless = ["pekka", "pekka"]'), "each once"),
        (DRAGONS.replace(WHEN, WHEN + '\nunless = ["Pekka"]'), "must be a unit name"),
        (DRAGONS.replace(WHEN, WHEN + '\nunless = ["dragon"]'), "in both when and unless"),
        (DRAGONS.replace('action = "deploy"', 'action = "ability"'), "has no points"),
        (DRAGONS + 'edges = ["sw"]\n', "unknown key"),
        (DRAGONS.split("  [[plan.step]]")[0], "missing key 'step'"),
    ],
)
def test_a_further_plan_is_validated_like_the_first(tmp_path, extra, message):
    with pytest.raises(VisionError, match=message):
        load_text(tmp_path, HEAD + extra)


def test_a_further_plan_must_fit_the_other_files():
    plan = shipped_attack_layout().plan
    dragons = plan.others[0]
    unknown_when = replace(dragons, when=("hog_rider",))
    with pytest.raises(VisionError, match="plan 'dragons': when: unknown unit 'hog_rider'"):
        rebuilt(replace(plan, others=(unknown_when,)))
    unknown_unless = replace(dragons, unless=("hog_rider",))
    with pytest.raises(VisionError, match="plan 'dragons': unless: unknown unit 'hog_rider'"):
        rebuilt(replace(plan, others=(unknown_unless,)))
    far = replace(dragons, steps=(Step("dragon", Action.DEPLOY, (8,)),))
    with pytest.raises(VisionError, match="plan 'dragons': step 1 'dragon': .* only 7"):
        rebuilt(replace(plan, others=(far,)))


# --- the choice ---------------------------------------------------------------------------


def test_the_shipped_file_has_a_pekka_plan_and_a_dragon_plan():
    plan = load_attack_plan(PLAN_TOML)
    assert plan.name == "pekka" and [o.name for o in plan.others] == [
        "dragons",
        "electro",
        "riders",
        "dragons_high",
    ]
    assert choose_plan(plan, DRAGON_UNITS).name == "dragons"
    assert choose_plan(plan, PEKKA_UNITS) is plan
    # Nothing the plans know (or nothing at all): the plan of the top, as before.
    assert choose_plan(plan, ["archer"]) is plan
    assert choose_plan(plan, []) is plan
    # One stray Dragon (a clan castle card) in a P.E.K.K.A army: still the P.E.K.K.A plan.
    assert choose_plan(plan, [*PEKKA_UNITS, "dragon"]) is plan
    assert choose_plan(plan, ["pekka", "dragon"]) is plan
    assert plan.others[0].unless == (
        "pekka",
        "dragon_rider",
        "royal_champion",
        "dragon_duke",
    )


def test_the_electro_plan_leaves_no_common_card_at_home():
    plan = load_attack_plan(PLAN_TOML)
    electro = plan.others[1]
    assert choose_plan(plan, ["electro_dragon", "barbarian_king", "archer_queen"]) is electro
    # One stray Electro Dragon does not switch another army over.
    assert choose_plan(plan, [*PEKKA_UNITS, "electro_dragon"]) is plan
    assert choose_plan(plan, [*DRAGON_UNITS, "electro_dragon"]).name == "dragons"
    deployed = {s.unit for s in electro.steps if s.action is Action.DEPLOY}
    heroes = {"barbarian_king", "archer_queen", "grand_warden", "minion_prince"}
    heroes |= {"royal_champion", "dragon_duke"}
    assert deployed >= heroes | {"wall_wrecker", "stone_slammer", "clan_banner", "balloon"}
    assert {s.unit for s in electro.steps if s.action is Action.ABILITY} == heroes
    assert electro.steps[-1].action is Action.SPELLS_LEFT


def test_the_plan_of_the_dragon_riders_uses_the_whole_army():
    """7 Dragons, 8 Riders, 5 Totem, 2 Rage, 2 Freeze and the four heroes (26.12.)."""
    plan = load_attack_plan(PLAN_TOML)
    riders = plan.others[2]
    army = {"dragon": 7, "dragon_rider": 8, "totem_spell": 5, "rage_spell": 2, "freeze_spell": 2}
    heroes = {"minion_prince", "dragon_duke", "grand_warden", "royal_champion"}
    assert choose_plan(plan, [*army, *heroes]) is riders
    assert choose_plan(plan, [*army, *heroes, "electro_dragon"]) is riders
    assert riders.aim_spells
    placed = {
        unit: sum(len(s.points) * s.each for s in riders.steps if s.unit == unit) for unit in army
    }
    assert placed == army
    deployed = {s.unit for s in riders.steps if s.action is Action.DEPLOY}
    assert deployed >= heroes | {"wall_wrecker", "stone_slammer", "clan_banner"}
    assert {s.unit for s in riders.steps if s.action is Action.ABILITY} >= heroes
    assert riders.steps[-1].action is Action.SPELLS_LEFT
    # The Duke is stronger alone: nobody else on his point or the one beside it.
    duke = next(s for s in riders.steps if s.unit == "dragon_duke")
    beside = [s for s in riders.steps if s.action is Action.DEPLOY and {2, 3} & set(s.points)]
    assert duke.points == (2,) and beside == [duke]


def test_the_plan_of_the_many_dragons_is_the_electro_plan_with_other_troops():
    """17 Dragons, 5 Rage, 1 Freeze (30.12.): nothing else differs from the Electro Dragons."""
    plan = load_attack_plan(PLAN_TOML)
    electro, high = plan.others[1], plan.others[3]
    heroes = ["minion_prince", "dragon_duke", "grand_warden", "royal_champion"]
    army = ["dragon", "rage_spell", "freeze_spell", *heroes]
    assert choose_plan(plan, army) is high and high.aim_spells
    assert choose_plan(plan, [*army, "electro_dragon"]) is high
    assert choose_plan(plan, [*army, "dragon_rider"]).name == "riders"
    assert choose_plan(plan, [*army, "pekka"]) is plan
    # One of the two is enough: the other may be away for an upgrade. With neither: the old plan.
    late = ("dragon_duke", "royal_champion")
    for away in late:
        assert choose_plan(plan, [u for u in army if u != away]) is high
    assert choose_plan(plan, [u for u in army if u not in late]).name == "dragons"
    assert sum(len(s.points) * s.each for s in high.steps if s.unit == "dragon") == 17

    def others(one):
        return [s for s in one.steps if s.unit not in ("dragon", "electro_dragon")]

    assert others(high) == others(electro)


def test_aim_spells_is_true_or_false(tmp_path):
    aimed = load_text(tmp_path, HEAD + DRAGONS.replace(WHEN, WHEN + "\naim_spells = true"))
    assert aimed.others[0].aim_spells and not aimed.aim_spells
    with pytest.raises(VisionError, match="aim_spells"):
        load_text(tmp_path, HEAD + DRAGONS.replace(WHEN, WHEN + "\naim_spells = 1"))


def test_unless_rules_a_plan_out(tmp_path):
    extra = DRAGONS.replace(WHEN, WHEN + '\nunless = ["pekka"]')
    plan = load_text(tmp_path, HEAD + extra)
    assert plan.others[0].unless == ("pekka",)
    assert choose_plan(plan, ["dragon", "balloon"]).name == "dragons"
    assert choose_plan(plan, ["dragon", "pekka"]) is plan
    # Without unless, the plan stays as it was: no unit rules it out.
    assert load_text(tmp_path, HEAD + DRAGONS).others[0].unless == ()


def test_the_dragon_plan_uses_every_card_of_the_dragon_army():
    dragons = load_attack_plan(PLAN_TOML).others[0]
    named = {step.unit for step in dragons.steps} - {ANY_SPELL}
    # The siege card is the Wall Wrecker of the clan castle or else the Stone Slammer (or the
    # banner of a filled clan castle, whose Rage is a card of its own); the Archer
    # Queen takes the King's slot while he is upgrading.
    assert named == {
        *DRAGON_UNITS,
        "stone_slammer",
        "battle_blimp",
        "flame_flinger",
        "siege_barracks",
        "clan_banner",
        "archer_queen",
        "rage_spell_clan",
    }
    siege_units = ("wall_wrecker", *CHOICES)
    sieges = [s for s in dragons.steps if s.unit in siege_units]
    assert [(s.unit, s.points, s.at_s) for s in sieges] == [
        ("wall_wrecker", (1,), 20.0),
        ("stone_slammer", (1,), 20.0),
        ("battle_blimp", (1,), 20.0),
        ("flame_flinger", (1,), 20.0),
        ("siege_barracks", (1,), 20.0),
        ("clan_banner", (1,), 20.0),
    ]
    deploys = [s for s in dragons.steps if s.unit == "dragon"]
    assert sum(len(s.points) * s.each for s in deploys) == KINDS["dragon"][1]
    # A funnel: two on either side at once, the seven others later and close to the middle.
    funnel, *body = deploys
    assert (set(funnel.points), funnel.each, funnel.at_s) == ({2, 3, 4, 5}, 1, 0.0)
    assert body and all(set(s.points) <= {6, 1, 7} and s.at_s >= 8 for s in body)
    balloons = [s for s in dragons.steps if s.unit == "balloon"]
    assert sum(len(s.points) * s.each for s in balloons) == KINDS["balloon"][1]
    assert all(s.at_s >= 15 for s in balloons)
    assert [s.unit for s in dragons.steps if s.action is Action.ABILITY] == [
        "barbarian_king",
        "archer_queen",
        "minion_prince",
        "grand_warden",
    ]
    queen = [(s.action, s.points, s.at_s) for s in dragons.steps if s.unit == "archer_queen"]
    king = [(s.action, s.points, s.at_s) for s in dragons.steps if s.unit == "barbarian_king"]
    assert queen == king
    assert dragons.steps[-1].action is Action.SPELLS_LEFT
    # Done long before the battle clock shows its last minute (and the speed button).
    assert dragons.steps[-1].at_s <= 60


# --- whole attacks ------------------------------------------------------------------------


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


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


def chosen(logs) -> list[str]:
    return [r.getMessage() for r in logs.records if "event=attack_plan_chosen" in r.getMessage()]


def test_the_dragon_army_is_played_by_the_dragon_plan_to_the_last_card(config, clock, logs):
    sim = AttackSim(clock)
    sim.cards = [Card(unit, x, *KINDS[unit]) for unit, x in frames.DRAGON_ARMY]
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == [] and result.report.wasted == []
    assert chosen(logs) == ["event=attack_plan_chosen name=dragons"]
    assert result.report.deployed == {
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
    assert result.report.abilities == ["barbarian_king", "minion_prince", "grand_warden"]
    assert sim.abilities == ["barbarian_king", "minion_prince", "grand_warden"]
    # Nothing is left in the bar.
    for card in sim.cards:
        assert card.state in (CardState.EMPTY, CardState.DEPLOYED, CardState.SPENT), card
    # The funnel goes first, on both sides of the first edge; then the body of Dragons.
    units = [unit for unit, _ in sim.deployed]
    assert units[:13] == ["dragon"] * 4 + ["baby_dragon"] * 2 + ["dragon"] * 7
    first = {point for unit, point in sim.deployed[:4]}
    assert len(first) == 4 and {sim.edge_of(point) for point in first} == {"sw"}
    body = {point for unit, point in sim.deployed[6:13]}
    assert len(body) == 3 and not body & first
    assert units.index("balloon") > units.index("minion_prince")


def test_the_pekka_army_is_still_played_by_the_plan_of_the_top(config, clock, logs):
    sim = AttackSim(clock)
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert chosen(logs) == ["event=attack_plan_chosen name=pekka"]
    assert result.report.deployed["pekka"] == 11


def test_an_army_no_plan_knows_gets_the_plan_of_the_top(config, clock, logs):
    # Only Archers and a Rage: no plan names this army; the top plan plays what it can.
    sim = AttackSim(clock)
    sim.cards = [Card(unit, x, *KINDS[unit]) for unit, x in frames.ARMY if unit in ("archer",)]
    sim.cards.append(Card("rage_spell", 745, *KINDS["rage_spell"]))
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert chosen(logs) == ["event=attack_plan_chosen name=pekka"]
    assert result.report.deployed == {"archer": 5, "rage_spell": 1}
