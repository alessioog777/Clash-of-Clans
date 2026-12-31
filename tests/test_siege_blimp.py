"""Whole attacks with the Battle Blimp: the trial against the Stone Slammer (``siege_trial``),
and a Blimp that is on the siege card without it. The window of the model is the live one of
2026-12-30 (``siege_rig``)."""

import json
from dataclasses import replace

import pytest
from attack_rig import shipped_attack_layout
from siege_rig import CLAN_RAGE, OTHER, SiegeSim
from test_attack_siege import ARMY, attack, kinds_of, logs, messages, slow_change  # noqa: F401

from cocbot import attack_siege
from cocbot.attack import AttackStatus
from cocbot.attack_battle import Battle
from cocbot.geometry import Point
from cocbot.siege_look import BANNER, BLIMP, FLINGER, SLAMMER
from cocbot.siege_trial import LINES_NAME, TURNS_NAME, SiegeTrial

BOTH = (BLIMP, OTHER, OTHER, OTHER, SLAMMER)
NAMES = {BANNER: "banner", SLAMMER: "slammer", BLIMP: "blimp"}


@pytest.fixture
def trial(tmp_path):
    return SiegeTrial("dragons", tmp_path)


def turn(tmp_path, *left: str) -> None:
    (tmp_path / TURNS_NAME).write_text(json.dumps({"left": {"dragons": left}}), encoding="utf-8")


def turns(tmp_path):
    path = tmp_path / TURNS_NAME
    return json.loads(path.read_text(encoding="utf-8"))["left"] if path.exists() else None


def lines(tmp_path) -> list[dict]:
    path = tmp_path / LINES_NAME
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def assert_whole(sim, result, siege: str) -> None:
    """Everything went out, the machine at its point of the plan, and the window is closed."""
    assert result.status is AttackStatus.DONE and sim.bad == [] and not sim.window
    army = {unit: n for unit, n in ARMY.items() if any(c.unit == unit for c in sim.cards)}
    assert result.report.deployed == {**army, siege: 1}
    assert [point for unit, point in sim.deployed if unit == siege] == [Point(271, 464)]


# --- the trial is on ----------------------------------------------------------------------


@pytest.mark.parametrize("side", [SLAMMER, BLIMP])
@pytest.mark.parametrize("start", [SLAMMER, BLIMP, BANNER])
def test_the_window_is_opened_for_both_sides_and_every_start_card(
    config, clock, tmp_path, trial, start, side
):
    turn(tmp_path, side)
    offer = (BANNER, BLIMP, SLAMMER) if start == BANNER else BOTH
    sim = SiegeSim(clock, siege=start, offer=offer)
    result = attack(config, sim, clock, siege_trial=trial)
    assert_whole(sim, result, side)
    assert kinds_of(sim) == ["swap", NAMES[side]]
    (line,) = lines(tmp_path)
    assert line.pop("time")[:2] == "20"
    battle = result.battle
    assert line == {
        "plan": "dragons",
        "castle_filled": True,
        "start": start,
        "card": side,
        "offered": [SLAMMER, BLIMP],
        "assigned": side,
        "why": "",
        "deployed": side,
        "side": result.report.side,
        "hall_level": None,
        "stars": battle.stars,
        "percent": battle.percent,
        "hall_down": True,
    }
    assert turns(tmp_path) == {"dragons": []}


def test_the_order_goes_on_after_a_restart(config, clock, tmp_path):
    for _ in range(4):
        sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
        attack(config, sim, clock, siege_trial=SiegeTrial("dragons", tmp_path))
    sides = [line["assigned"] for line in lines(tmp_path)]
    assert set(sides[:2]) == set(sides[2:]) == {SLAMMER, BLIMP}


@pytest.mark.parametrize("start", [SLAMMER, BANNER])
def test_without_the_blimp_on_offer_no_turn_is_used(config, clock, tmp_path, trial, start):
    turn(tmp_path, BLIMP, SLAMMER)
    offer = (OTHER, OTHER, SLAMMER) if start == SLAMMER else (BANNER, SLAMMER)
    sim = SiegeSim(clock, siege=start, offer=offer)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), SLAMMER)
    assert kinds_of(sim) == ["swap", "slammer"]
    (line,) = lines(tmp_path)
    assert (line["offered"], line["assigned"], line["why"]) == ([SLAMMER], None, "not_offered")
    assert turns(tmp_path) == {"dragons": [BLIMP, SLAMMER]}


def test_without_the_slammer_on_offer_the_blimp_stays_and_no_turn_is_used(
    config, clock, tmp_path, trial
):
    sim = SiegeSim(clock, siege=BLIMP, offer=(BLIMP, OTHER))
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert kinds_of(sim) == ["swap", "blimp"] and turns(tmp_path) is None
    assert lines(tmp_path)[0]["why"] == "not_offered"


def test_a_blimp_that_comes_in_late_is_still_seen(config, clock, tmp_path, trial):
    turn(tmp_path, BLIMP)
    sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
    sim.cards_s = 0.3
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert lines(tmp_path)[0]["offered"] == [SLAMMER, BLIMP]


def test_twins_in_the_window(config, clock, tmp_path, trial):
    turn(tmp_path, BLIMP)
    sim = SiegeSim(clock, siege=SLAMMER, offer=(BLIMP, SLAMMER, BLIMP, OTHER, SLAMMER))
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert kinds_of(sim) == ["swap", "blimp"]


@pytest.mark.parametrize("look_s", [0.0, 0.25])
def test_a_failed_change_counts_for_its_side(
    config, clock, tmp_path, trial, monkeypatch, logs, look_s  # noqa: F811
):  # fmt: skip
    turn(tmp_path, BLIMP, SLAMMER)
    sim = SiegeSim(clock, {"blimp_dead"}, siege=SLAMMER, offer=BOTH)
    slow_change(monkeypatch, sim, look_s)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), SLAMMER)
    # The window is closed with the card that was there before.
    assert kinds_of(sim)[-1] == "slammer"
    (line,) = lines(tmp_path)
    assert (line["assigned"], line["card"], line["deployed"]) == (BLIMP, SLAMMER, SLAMMER)
    assert turns(tmp_path) == {"dragons": [SLAMMER]}
    (event,) = messages(logs, "attack_siege")
    assert "changed=False" in event and f"trial={BLIMP}" in event
    assert float(event.rsplit("=", 1)[1]) <= 6.0


def test_a_window_that_never_opens_uses_no_turn(config, clock, tmp_path, trial):
    sim = SiegeSim(clock, {"no_open"}, siege=SLAMMER, offer=BOTH)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), SLAMMER)
    assert kinds_of(sim) == ["swap"]
    (line,) = lines(tmp_path)
    assert (line["offered"], line["assigned"], line["why"]) == (None, None, "no_window")
    assert turns(tmp_path) is None


@pytest.mark.parametrize("open_s", [2.7, 6.0])
def test_a_window_that_opens_too_late_is_closed_again(config, clock, tmp_path, trial, open_s):
    sim = SiegeSim(clock, siege=BLIMP, offer=BOTH)
    sim.open_s = open_s
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert kinds_of(sim) == ["swap", "blimp"] and lines(tmp_path)[0]["why"] == "no_window"


def test_a_window_that_the_second_tap_opens_again_is_closed(config, clock, tmp_path, trial):
    turn(tmp_path, BLIMP)
    sim = SiegeSim(clock, siege=BANNER, offer=(BANNER, BLIMP, SLAMMER))
    sim.open_s = 1.2
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert kinds_of(sim) == ["swap", "swap", "blimp", "blimp"]


@pytest.mark.parametrize(("look_s", "tap_s"), [(0.0, 1.3), (0.15, 1.3), (0.3, 1.0)])
def test_a_slow_tap_is_waited_for(config, clock, tmp_path, trial, monkeypatch, look_s, tap_s):
    turn(tmp_path, BLIMP)
    sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
    sim.slammer_s = tap_s
    slow_change(monkeypatch, sim, look_s)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert lines(tmp_path)[0]["card"] == BLIMP


@pytest.mark.parametrize("card_s", [6.0, 25.0])
def test_a_card_that_changes_only_later_goes_out_under_its_name(
    config, clock, tmp_path, trial, logs, card_s  # noqa: F811
):  # fmt: skip
    turn(tmp_path, BLIMP)
    sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
    sim.card_s = card_s
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert len(messages(logs, "attack_siege_late")) == 1
    (line,) = lines(tmp_path)
    assert (line["card"], line["deployed"]) == (BLIMP, BLIMP)


@pytest.mark.parametrize("start", [SLAMMER, BLIMP])
def test_a_window_that_is_not_known_is_closed_beside_it(config, clock, tmp_path, trial, start):
    """31.12.: it stayed open until the battle was over."""
    sim = SiegeSim(clock, {"no_title"}, siege=start, offer=BOTH)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), start)
    assert kinds_of(sim) == ["swap", "outside"]
    assert lines(tmp_path)[0]["why"] == "no_window" and turns(tmp_path) is None


def test_a_window_that_does_not_close_deploys_nothing_and_uses_no_turn(
    config, clock, tmp_path, trial
):
    turn(tmp_path, BLIMP, SLAMMER)
    sim = SiegeSim(clock, {"stuck"}, siege=SLAMMER, offer=BOTH)
    result = attack(config, sim, clock, siege_trial=trial)
    assert sim.bad == [] and sim.map_taps == [] and sim.deployed == []
    assert not result.committed and "no lit enemy village" in result.reason
    assert kinds_of(sim) == ["swap", "blimp", "blimp", "slammer", "outside", "outside", "blimp"]
    assert lines(tmp_path) == [] and turns(tmp_path) == {"dragons": [BLIMP, SLAMMER]}


@pytest.mark.parametrize("look_s", [0.0, 0.15, 0.3])
@pytest.mark.parametrize(
    ("start", "offer"),
    [(SLAMMER, BOTH), (BLIMP, BOTH), (SLAMMER, (OTHER, SLAMMER)), (BLIMP, (BLIMP, OTHER))],
)
def test_a_machine_that_is_chosen_already_need_not_close_the_window(
    config, clock, tmp_path, trial, monkeypatch, logs, start, offer, look_s  # noqa: F811
):  # fmt: skip
    """Nobody saw yet what a tap on it does: a tap beside the window closes it as well."""
    turn(tmp_path, start)
    sim = SiegeSim(clock, {"same_dead"}, siege=start, offer=offer)
    slow_change(monkeypatch, sim, look_s)
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), start)
    assert kinds_of(sim) == ["swap", NAMES[start], "outside"]
    (event,) = messages(logs, "attack_siege")
    assert "changed=True" in event and float(event.rsplit("=", 1)[1]) <= 6.0
    assert lines(tmp_path)[0]["card"] == start


@pytest.mark.parametrize("card_s", [0.0, 0.3, 1.0])
@pytest.mark.parametrize("start", [SLAMMER, BLIMP])
def test_the_last_way_to_close_the_window_is_another_machine(
    config, clock, tmp_path, trial, logs, start, card_s  # noqa: F811
):  # fmt: skip
    """Better than no battle. The card shows the old machine a little longer: that is no
    proof, and the new one goes out under its own name."""
    other = BLIMP if start == SLAMMER else SLAMMER
    turn(tmp_path, start)
    sim = SiegeSim(clock, {"same_dead", "outside_dead"}, siege=start, offer=BOTH)
    sim.card_s = card_s
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), other)
    assert kinds_of(sim) == ["swap", NAMES[start], "outside", "outside", NAMES[other]]
    assert "changed=False" in messages(logs, "attack_siege")[0]
    (line,) = lines(tmp_path)
    assert (line["assigned"], line["card"], line["deployed"]) == (start, other, other)


@pytest.mark.parametrize("card_s", [0.0, 0.3, 1.0])
def test_a_start_card_that_the_window_does_not_show_is_no_proof_either(
    config, clock, tmp_path, trial, card_s
):
    sim = SiegeSim(clock, {"outside_dead"}, siege=SLAMMER, offer=(BLIMP, OTHER))
    sim.card_s = card_s
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), BLIMP)
    assert kinds_of(sim) == ["swap", "outside", "outside", "blimp"]
    (line,) = lines(tmp_path)
    assert (line["why"], line["card"], line["deployed"]) == ("not_offered", BLIMP, BLIMP)


def test_a_start_card_that_the_window_does_not_show_stays(config, clock, tmp_path, trial):
    sim = SiegeSim(clock, siege=SLAMMER, offer=(BLIMP, OTHER))
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), SLAMMER)
    assert kinds_of(sim) == ["swap", "outside"]


@pytest.mark.parametrize(
    ("faults", "taps", "siege"),
    [
        ({"same_dead"}, ["blimp", "outside"], BLIMP),
        ({"same_dead", "outside_dead"}, ["blimp", "outside", "outside", "slammer"], SLAMMER),
    ],
)
def test_a_window_that_opens_late_is_closed_in_every_way_with_time_between(
    config, clock, tmp_path, trial, faults, taps, siege
):
    sim = SiegeSim(clock, faults, siege=BLIMP, offer=BOTH)
    sim.open_s, sim.card_s = 6.0, 0.3
    assert_whole(sim, attack(config, sim, clock, siege_trial=trial), siege)
    assert kinds_of(sim) == ["swap", *taps]
    times = [at for _, at in sim.siege_taps[1:]]
    assert all(b - a >= attack_siege.TAP_S for a, b in zip(times, times[1:], strict=False))


def test_a_battle_that_is_ended_for_free_uses_no_turn(config, clock, tmp_path, trial):
    turn(tmp_path, BLIMP, SLAMMER)
    sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
    sim.red = {"sw", "se", "nw", "ne"}
    result = attack(config, sim, clock, siege_trial=trial)
    assert sim.bad == [] and sim.siege.unit == BLIMP and result.home
    assert sim.deployed == [] and sim.pressed[-1] == "end_battle"
    assert lines(tmp_path) == [] and turns(tmp_path) == {"dragons": [BLIMP, SLAMMER]}


# --- no turn, and no tap ------------------------------------------------------------------


def run(config, clock, *, siege=SLAMMER, trial=None, rage=True, offer=BOTH, **kwargs):
    sim = SiegeSim(clock, siege=siege, offer=offer)
    if not rage:
        sim.cards = [card for card in sim.cards if card.unit != CLAN_RAGE]
    return sim, attack(config, sim, clock, siege_trial=trial, **kwargs)


def test_off_costs_no_tap_no_look_and_no_file(config, clock, monkeypatch, tmp_path):
    sim, result = run(config, clock)
    assert_whole(sim, result, SLAMMER)
    assert sim.siege_taps == [] and lines(tmp_path) == [] and turns(tmp_path) is None
    monkeypatch.setattr(Battle, "_change_siege", lambda self, plan: None)
    again = type(clock)()
    other, _ = run(config, again)
    assert (again.now, other.screenshots) == (clock.now, sim.screenshots)


@pytest.mark.parametrize("why", ["castle_empty", "late", "other_plan", "counted"])
def test_a_battle_that_does_not_take_part_costs_no_tap(
    config, clock, tmp_path, trial, monkeypatch, why
):
    more = {}
    if why == "late":
        monkeypatch.setattr(attack_siege, "LATEST_S", -1.0)
    if why == "other_plan":
        trial = SiegeTrial("electro", tmp_path)
    if why == "counted":
        more["counted"] = True
    sim, result = run(config, clock, trial=trial, rage=why != "castle_empty", **more)
    assert_whole(sim, result, SLAMMER)
    assert sim.siege_taps == [] and turns(tmp_path) is None
    found = [(line["why"], line["assigned"], line["deployed"]) for line in lines(tmp_path)]
    assert found == ([(why, None, SLAMMER)] if why in ("castle_empty", "late") else [])


@pytest.mark.parametrize("why", ["off", "castle_empty", "counted"])
def test_a_blimp_left_on_the_card_is_changed_back(config, clock, trial, why):
    """The game remembers the machine that was chosen last."""
    sim, result = run(
        config,
        clock,
        siege=BLIMP,
        trial=None if why == "off" else trial,
        rage=why != "castle_empty",
        counted=why == "counted",
    )
    assert_whole(sim, result, SLAMMER)
    assert kinds_of(sim) == ["swap", "slammer"]


def test_a_blimp_without_a_slammer_on_offer_goes_out_itself(config, clock):
    sim = SiegeSim(clock, siege=BLIMP, offer=(BLIMP, OTHER))
    assert_whole(sim, attack(config, sim, clock), BLIMP)
    assert kinds_of(sim) == ["swap", "blimp"]


@pytest.mark.parametrize("counted", [False, True])
def test_a_blimp_without_a_slammer_on_offer_goes_out_when_its_tap_does_nothing(
    config, clock, counted
):
    sim = SiegeSim(clock, {"same_dead"}, siege=BLIMP, offer=(BLIMP, OTHER))
    assert_whole(sim, attack(config, sim, clock, counted=counted), BLIMP)
    assert kinds_of(sim) == ["swap", "blimp", "outside"]


@pytest.mark.parametrize("start", [FLINGER, OTHER])
@pytest.mark.parametrize("why", ["off", "castle_empty"])
def test_the_machine_the_game_put_there_is_changed_for_the_slammer(
    config, clock, trial, tmp_path, start, why
):
    """31.12.: after the donated Blimp the card showed the Flame Flinger, not known then, and
    it stayed at home."""
    on = why != "off"
    sim, result = run(
        config,
        clock,
        siege=start,
        trial=trial if on else None,
        rage=not on,
        offer=(FLINGER, OTHER, SLAMMER),
    )
    assert_whole(sim, result, SLAMMER)
    assert kinds_of(sim) == ["swap", "slammer"]
    found = [(line["why"], line["start"], line["deployed"]) for line in lines(tmp_path)]
    assert found == ([("castle_empty", start, SLAMMER)] if on else [])


@pytest.mark.parametrize("start", [FLINGER, OTHER])
def test_without_a_slammer_the_machine_on_the_card_goes_out(config, clock, start):
    sim = SiegeSim(clock, siege=start, offer=(FLINGER, OTHER))
    assert_whole(sim, attack(config, sim, clock), start)
    assert kinds_of(sim) == ["swap", "flinger" if start == FLINGER else "other"]


def test_a_blimp_goes_out_itself_when_it_is_too_late_for_a_change(config, clock, monkeypatch):
    monkeypatch.setattr(attack_siege, "LATEST_S", -1.0)
    sim, result = run(config, clock, siege=BLIMP)
    assert_whole(sim, result, BLIMP)
    assert sim.siege_taps == []


def test_a_plan_of_before_without_the_step_plays_as_before(config, clock, trial, tmp_path):
    layout = shipped_attack_layout()
    old = tuple(
        replace(plan, steps=tuple(s for s in plan.steps if s.unit != BLIMP))
        for plan in layout.plan.others
    )
    layout = replace(layout, plan=replace(layout.plan, others=old))
    sim = SiegeSim(clock, siege=SLAMMER, offer=BOTH)
    assert_whole(sim, attack(config, sim, clock, layout), SLAMMER)
    assert sim.siege_taps == []
