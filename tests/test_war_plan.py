import json
from contextlib import nullcontext
from dataclasses import replace

import cv2
import pytest
from frames import shipped_classifier
from plan_frames import SHIFTS, profile_frame, scout_frame
from test_war_advice import profile
from test_war_judge import base, with_low
from war_game import ground

from cocbot import cli, war_plan_cli
from cocbot.config import load_config
from cocbot.errors import InputError
from cocbot.war_advice import Chance
from cocbot.war_plan import NO_SIDE, measure_attacker, plan_for_friend, plan_for_own


def frames(member):
    return [profile_frame(member, shift) for shift in SHIFTS]


@pytest.mark.parametrize("member", ["m01", "m08", "m15"])
@pytest.mark.parametrize("plan_for", [plan_for_own, plan_for_friend])
def test_a_whole_plan_from_pictures(member, plan_for):
    plan = plan_for(frames(member), base((22, 38)))
    text = "\n".join(plan.lines())
    for part in ("Chance: ", "Troops (", "Request: ", "Attack from: bottom left", "  1. ",
                 "Not read from the picture: traps"):  # fmt: skip
        assert part in text
    assert "{" not in text
    assert "guarantee" not in text
    assert json.loads(json.dumps(plan.as_dict()))["lines"] == plan.lines()


def test_the_own_plan_says_whether_the_bot_can_play_it():
    own, friend = (make(frames("m08"), base()) for make in (plan_for_own, plan_for_friend))
    assert own.bot_can_play
    assert any("never played a war attack" in note for note in own.notes)
    assert not any("bot" in note for note in friend.notes)


def test_an_unknown_base_gives_an_army_but_no_side_and_no_chance():
    plan = plan_for_friend(frames("m15"), ground((90, 140, 130)))
    assert (plan.enemy, plan.side, plan.chance) == (None, None, Chance.UNKNOWN)
    assert plan.offer is not None and plan.request is not None
    assert any(NO_SIDE in step for step in plan.steps)
    assert "{" not in "".join(plan.steps)


def test_pictures_that_are_no_profile_give_no_army():
    plan = plan_for_friend([ground((90, 90, 90))], base())
    assert (plan.profile_read, plan.offer, plan.chance) == (False, None, Chance.UNKNOWN)
    assert plan.lines()


def unseen_hall(hall, least):
    """A player whose hall picture is not one of the stored ones."""
    locked = ["royal_champion", "dragon_duke", "log_launcher", "battle_blimp"]
    return replace(profile(hall, locked=locked), hall=None, at_least=least)


def test_a_hall_that_is_only_proven_is_never_told_as_the_hall():
    plan = plan_for_friend(unseen_hall(12, 11), base((22, 38), hall=12))
    text = "\n".join(plan.lines())
    assert "Attacker (friend): at least Town Hall 11;" in text
    assert "fills a castle of Town Hall 11 with 35 troop" in text
    assert "the real one may be larger" in text
    assert "--hall" in text
    assert plan.chance is Chance.UNKNOWN
    said = plan.as_dict()
    assert (said["town_hall"], said["town_hall_exact"], said["town_hall_at_least"]) == (
        None, False, 11)  # fmt: skip


def test_the_stated_hall_makes_it_certain():
    plan = plan_for_friend(unseen_hall(12, 10), base((22, 38), hall=12), hall=12)
    text = "\n".join(plan.lines())
    assert "Attacker (friend): Town Hall 12;" in text
    assert "at least" not in text
    assert "Troops (280)" in text
    assert "with 40 troop" in text
    assert plan.chance is not Chance.UNKNOWN
    assert plan.as_dict()["town_hall"] == 12
    assert plan.as_dict()["town_hall_exact"] is True
    assert len(plan.offer.heroes) == 3


def test_what_is_stated_but_cannot_be_is_not_used():
    player = unseen_hall(14, 14)
    low = measure_attacker(player, hall=12)
    assert (low.hall, low.exact) == (14, False)
    assert "the units need at least 14" in low.notes[0]
    big = measure_attacker(player, hall=14, camp=320)
    assert (big.hall, big.exact, big.camp) == (14, True, None)
    assert "cannot have them" in big.notes[0]
    other = measure_attacker(replace(player, hall=18), hall=17)
    assert (other.hall, other.exact) == (17, True)
    assert "looked like 18" in other.notes[0]


def test_big_camps_and_the_newest_hall_prove_a_hall():
    camps = measure_attacker(unseen_hall(12, 12), camp=300)
    assert (camps.hall, camps.exact, camps.camp) == (13, False, 300)
    newest = measure_attacker(unseen_hall(19, 19))
    assert (newest.hall, newest.exact) == (19, True)
    assert measure_attacker(None).hall is None


def test_stated_camps_are_filled():
    plan = plan_for_friend(profile(15), base((22, 38)), camp=290)
    assert plan.offer.space == plan.as_dict()["troop_space"] == 290
    assert not any("camps were not read" in note for note in plan.notes)


def test_steps_leave_out_what_the_player_has_not():
    plan = plan_for_friend(unseen_hall(12, 12), base((22, 38), hall=12), hall=12)
    assert any(o.army.name == "Yeti smash" for o in (plan.offer, *plan.others))
    text = "\n".join(plan.lines())
    assert "Siege machine: none unlocked" in text
    assert "Royal Champion" not in text
    assert "siege machine" not in text


def test_the_nearest_air_defense_is_not_a_tiny_one():
    player = profile(13, locked=["yeti", "electro_dragon", "root_rider"])
    plain = base((22, 30), ((22, 34), (30, 34), (8, 8), (36, 8)), hall=18)
    steps = plan_for_friend(player, plain).steps
    assert "the nearest Air Defense is 10 tiles inside" in steps[0]
    assert plan_for_friend(player, with_low(plain, (22, 43))).steps == steps


# --- the command -----------------------------------------------------------------------------
def call(*argv, connect=None):
    def none():
        raise AssertionError("saved pictures need no game")

    return war_plan_cli.cmd_war_plan(
        cli.build_parser().parse_args(["war-plan", *map(str, argv)]),
        load_config(),
        shipped_classifier(),
        connect or none,
        lambda _what: nullcontext(),
    )


def test_the_command_on_saved_pictures(tmp_path, capsys):
    paths = []
    for i, frame in enumerate([*frames("m08"), scout_frame(3)]):
        paths.append(tmp_path / f"{i}.png")
        cv2.imwrite(str(paths[-1]), frame)
    assert call("--profile", *paths[:3], "--base", paths[3], "--friend") == 0
    said = capsys.readouterr().out
    assert "Attacker (friend): Town Hall 18" in said
    assert "The enemy base was not recognised" in said
    assert call("--profile", *paths[:3], "--hall", 19, "--camp", 300) == 0
    said = capsys.readouterr().out
    assert "Attacker (you): Town Hall 19" in said
    assert "Troops (300)" in said


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("--member", 3),
        ("--enemy", 3),
        ("--member", 0, "--enemy", 3),
        ("--member", 3, "--enemy", 51),
        ("--base", "a.png"),
        ("--base", "a.png", "--member", 3, "--enemy", 3),
        ("--profile", "missing.png"),
        ("--profile", "a.png", "--dry-run"),
        ("--profile", "a.png", "--hall", 20),
        ("--profile", "a.png", "--hall", 0),
        ("--profile", "a.png", "--camp", 99),
        ("--member", 3, "--enemy", 3, "--camp", 353),
    ],
)
def test_what_the_command_refuses(argv):
    with pytest.raises(InputError):
        call(*argv)
