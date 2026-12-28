"""The way to profile and base, in a drawn game. The real game was never driven by it."""

import json
from contextlib import nullcontext
from dataclasses import dataclass, field

import pytest
from frames import data, put, shipped_classifier
from plan_frames import button, profile_frame, scout_frame
from war_game import HOME, WarGame, inside, map_frame

from cocbot import cli, war_plan_cli
from cocbot import war_scout_look as wl
from cocbot.config import load_config
from cocbot.errors import AdbError
from cocbot.geometry import Point, Region
from cocbot.profile_units import read_profile, scrolled
from cocbot.war_hand import WarStatus
from cocbot.war_plan_hand import PLAN_KINDS, check_plan_point, make_plan_hand
from cocbot.war_tap import KINDS, WarError

ADD_FRIEND = Region(140, 425, 200, 52)
ATTACK = Region(516, 648, 170, 58)
SCOUT = {True: Region(540, 686, 122, 32), False: Region(610, 660, 124, 32)}
OWN = {1: Region(340, 265, 90, 90), 2: Region(555, 290, 90, 90), 3: Region(775, 300, 90, 90)}
ALONE = Region(543, 611, 122, 33)  # on the Preparation Day
DAY_ATTACK = Region(606, 578, 132, 58)
ENEMY = {1: Region(395, 250, 90, 65), 2: Region(700, 288, 90, 65), 3: Region(820, 445, 95, 65)}
SCROLL = (406, 0, -405)


@dataclass
class PlanGame(WarGame):
    """Faults: late_day (the panel is that of the Battle Day after all), no_panel, no_scout,
    dead_arrow, turned (the arrows count the other way), jump, no_number, no_profile,
    stuck_profile."""

    number: int = 0  # of the shown scout view
    ours: bool = True
    panel: bool = False
    profile: bool = False
    page: int = 0
    member: str = "m08"
    swipes: int = 0
    seen: list[str] = field(default_factory=list)
    breaks_at: int = 0

    def screenshot(self):
        if self.breaks_at and self.looks == self.breaks_at:
            self.looks += 1
            raise AdbError("the picture failed")
        if self.place != "scout":
            frame = super().screenshot()
            if self.panel:
                middle = Point(600, 701) if self.ours else Point(670, 675)
                if self._alone:
                    middle = Point(603, 626)
                button(frame, "scout", middle)
            return frame
        self.looks += 1
        if self.profile:
            return profile_frame(self.member, SCROLL[self.page])
        return scout_frame(None if self.fault == "no_number" else self.number)

    @property
    def _alone(self):
        return self.header == "preparation" and self.fault != "late_day"

    def _leads_to(self, point):
        if self.panel:
            assert not inside(point, DAY_ATTACK), f"tapped Attack! at {point}"
        if self.place in ("own", "enemy"):
            self.ours = self.place == "own"
            if self.panel and inside(point, ALONE if self._alone else SCOUT[self.ours]):
                self.panel = False
                return "" if self.fault == "no_scout" else "scout"
            for number, body in (OWN if self.ours else ENEMY).items():
                if inside(point, body):
                    self.number, self.panel = number, self.fault != "no_panel"
                    return ""
            self.panel = False
            return super()._leads_to(point)
        if self.place == "scout":
            self._in_view(point)
            return self.place
        return super()._leads_to(point)

    def _in_view(self, point):
        if self.profile:
            assert not inside(point, ADD_FRIEND)
            assert inside(point, Region(1037, 63, 43, 43)), f"profile: tapped {point}"
            self.profile = self.fault == "stuck_profile"
            return
        assert not inside(point, ATTACK), f"tapped Attack! at {point}"
        if inside(point, HOME):
            self.place = "own" if self.ours else "enemy"
        elif inside(point, Region(185, 26, 28, 28)):
            self.profile, self.page = self.fault != "no_profile", 0
        else:
            step = 1 if inside(point, Region(736, 642, 50, 72)) else -1
            assert step == 1 or inside(point, Region(406, 642, 50, 72)), f"view: tapped {point}"
            step *= {"dead_arrow": 0, "turned": -1, "jump": 3}.get(self.fault, 1)
            self.number = (self.number - 1 + step) % 15 + 1

    def swipe(self, start, end, duration_ms=300):
        assert self.place == "scout" and self.profile
        self.swipes += 1
        self.page = min(self.page + 1, 2)


def visit(game, member=8, enemy=11, **more):
    saved = []
    hand = make_plan_hand(
        load_config(), shipped_classifier(), game, member=member, enemy=enemy,
        dry_run=more.pop("dry_run", False), save=lambda _f, label: saved.append(label),
        sleep=game.clock.sleep, clock=game.clock, **more,
    )  # fmt: skip
    return hand, hand.run(), saved


@pytest.mark.parametrize("header", ["ended", "preparation", "battle day"])
@pytest.mark.parametrize("fault", ["", "turned"])
def test_profile_and_base_of_the_picked_numbers(header, fault):
    game = PlanGame(header=header, fault=fault)
    hand, result, saved = visit(game)
    assert (result.status, game.place, saved) == (WarStatus.DONE, "village", [])
    assert [scrolled(frame) for frame in hand.profile] == list(SCROLL)
    assert read_profile(hand.profile).level("dragon") == 12
    assert wl.read_number(hand.base) == (11, 15)


def test_the_shorter_way_round_is_taken():
    game = PlanGame(header="preparation")
    hand, result, _ = visit(game, member=2, enemy=14)
    assert wl.read_number(hand.base) == (14, 15)
    # Base 3 of the enemy is nearest to 14; four steps to the left lead there.
    assert result.taps.count("scout_left") == 4
    assert "scout_right" not in result.taps


def test_only_one_side_when_the_other_is_left_out():
    hand, result, _ = visit(PlanGame(header="preparation"), member=None)
    assert result.status is WarStatus.DONE
    assert hand.profile == [] and hand.base is not None
    assert not set(result.taps) & {"profile_icon", "own_scout"}
    assert result.taps.count("early_scout") == 1


def test_the_lone_scout_counts_only_on_the_preparation_day():
    for header, seen in (("preparation", True), ("battle", False), ("ended", False)):
        frame = map_frame(True, header)
        button(frame, "scout", Point(603, 626))
        point = wl.scout_alone(frame)
        assert (point is not None) is seen, header
        assert wl.scout_button(frame, False) is None
        if point is not None:
            check_plan_point("early_scout", point)


def test_the_buttons_of_the_battle_day_are_used_whatever_the_header_said():
    hand, result, _ = visit(PlanGame(header="preparation", fault="late_day"))
    assert result.status is WarStatus.DONE and hand.base is not None
    assert "enemy_scout" in result.taps and "early_scout" not in result.taps


@pytest.mark.parametrize(
    "fault", ["no_panel", "no_scout", "dead_arrow", "jump", "no_number", "no_profile"]
)
def test_what_is_not_as_expected_ends_the_visit_in_the_village(fault):
    game = PlanGame(header="preparation", fault=fault)
    hand, result, saved = visit(game)
    assert (result.status, game.place) == (WarStatus.UNREADABLE, "village")
    assert hand.base is None
    assert "war_unexpected" in saved


def test_a_number_the_war_does_not_have():
    game = PlanGame(header="preparation")
    _, result, _ = visit(game, member=16)
    assert (result.status, game.place) == (WarStatus.UNREADABLE, "village")
    assert "only 15 bases" in result.reason


def test_a_profile_that_does_not_close_is_said():
    _, result, _ = visit(PlanGame(header="preparation", fault="stuck_profile"))
    assert result.status is WarStatus.STUCK


def test_a_stop_and_an_error_of_the_device_still_lead_home():
    game = PlanGame(header="preparation")
    _, result, _ = visit(game, halt=lambda: game.profile or game.place == "scout")
    assert (result.status, game.place) == (WarStatus.STOPPED, "village")
    game = PlanGame(header="preparation", breaks_at=30)
    with pytest.raises(AdbError):
        visit(game)
    assert game.place == "village"


def test_a_dry_run_sends_nothing():
    game = PlanGame(header="preparation")
    hand, result, _ = visit(game, dry_run=True)
    assert (result.status, game.taps, game.swipes) == (WarStatus.DRY, [], 0)
    assert hand.base is None


def test_no_kind_reaches_a_forbidden_button():
    assert not set(PLAN_KINDS) & set(KINDS)
    areas = (ATTACK, ADD_FRIEND, DAY_ATTACK, Region(684, 572, 132, 56),
             Region(17, 334, 86, 84))  # fmt: skip
    never = [Point(x, y) for r in areas
             for x in range(r.x, r.x + r.w, 6) for y in range(r.y, r.y + r.h, 6)]  # fmt: skip
    for kind in PLAN_KINDS:
        for point in never:
            with pytest.raises(WarError):
                check_plan_point(kind, point)


def test_the_live_command_writes_the_plan(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(war_plan_cli, "dump_saver", lambda _dir: lambda _f, _l: None)
    config = load_config()
    object.__setattr__(config.logging, "dir", tmp_path)
    game = PlanGame(header="preparation")
    args = cli.build_parser().parse_args(["war-plan", "--member", "8", "--enemy", "11", "--friend"])
    code = war_plan_cli.cmd_war_plan(
        args, config, shipped_classifier(), lambda: game, lambda _w: nullcontext(),
        game.clock.sleep, game.clock,
    )  # fmt: skip
    plan = json.loads((tmp_path / war_plan_cli.PLAN_FILE).read_text(encoding="utf-8"))
    assert (code, plan["member"], plan["enemy"], plan["town_hall"]) == (0, 8, 11, 18)
    assert plan["friend"] is True and plan["lines"]
    assert "war-plan: done" in capsys.readouterr().out


@pytest.mark.parametrize("number", range(1, 16))
def test_the_numbers_of_the_scout_view(number):
    frame = scout_frame(number, icon_x=130 + 15 * number)
    assert wl.scout_view(frame) == wl.ScoutView(number, 15)
    assert wl.profile_icon(frame) == Point(130 + 15 * number, 40)
    assert wl.scout_view(scout_frame(None)) == wl.ScoutView(None, None)
    assert wl.scout_view(profile_frame("m08")) is None


def test_a_first_digit_that_melts_into_a_wall_is_still_read():
    """One ink of five loses the "1" of this 13 in a light wall behind it and says 3."""
    frame = scout_frame(None)
    put(frame, data("war_plan/number_13_wall.png"), Point(wl.NUMBER.x, wl.NUMBER.y))
    assert wl.read_number(frame) == (13, 15)


@pytest.mark.parametrize(
    ("said", "number"),
    [("13 13 13 13 3", 13), ("13 13 13 3 3", 13), ("13 13 3 3 3", None), ("13 13 13 13 15", None),
     ("3 3 3 3 13", None), ("3 3 3 3 3", 3)],
)  # fmt: skip
def test_only_a_lost_first_digit_is_outvoted(monkeypatch, said, number):
    of_ink = dict(zip(wl.INKS, said.split(), strict=True))
    monkeypatch.setattr(wl, "glyphs", lambda _f, ink: [*map(int, of_ink[ink]), wl.SLASH, 1, 5])
    monkeypatch.setattr(wl, "_glyph", lambda patch: patch)
    assert wl.read_number(scout_frame(None)) == (None if number is None else (number, 15))
