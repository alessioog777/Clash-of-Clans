"""The page of the clan war for somebody who is not in the war, and the plan for a friend."""

import json
from dataclasses import replace

import pytest
from test_panel_clan import Rig
from test_panel_war import NOTHING, NOW, SIZE, Screen, enemies

from cocbot import panel_clan, war_friend
from cocbot.app_english import english
from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.panel_clan import SAME_VISIT_S, THINK_S, Stage
from cocbot.panel_input import CTRL_C, ESC, Click, Nav, Wheel
from cocbot.panel_run import FOREIGN_AFTER_S, RunStatus
from cocbot.panel_war import MIN_HEIGHT, MIN_WIDTH, Act, PageOrder
from cocbot.panel_war_text import NO_WAR, OTHER_ACCOUNT, PART_UNKNOWN, WHY_NOT, refusal
from cocbot.war_files import ListPhase, WarList, read_pick
from cocbot.war_friend import NOT_YET, friend_plan, saved_plan
from cocbot.war_look import WarLook, WarPhase, WarScreen
from cocbot.war_status import NOT_IN_WAR, Part, WarNow, WarState, save_now

AT = NOW.timestamp()
WATCHING = WarLook(WarScreen.MAP_OWN, WarPhase.BATTLE, True, (), 80_000)
OUT = {"phase": ListPhase.BATTLE, "spectator": True}


# -- not in the war ----------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(MIN_WIDTH + 1, MIN_HEIGHT), SIZE])
@pytest.mark.parametrize(
    ("changes", "why"), [(OUT, NOT_IN_WAR), ({"phase": ListPhase.ENDED}, NO_WAR)]
)
def test_who_is_not_in_the_war_cannot_choose(changes, why, size):
    screen = Screen(enemies(**changes), size=size)
    assert why in screen.texts and "PREVIEW" not in screen.text
    assert screen.painted.hits == {}
    screen.send(Click(5, 9))
    assert screen.page.asking is None
    assert screen.send("4", "\r") == NOTHING and screen.page.asking is None
    assert "no target" in screen.text or "cannot choose" in screen.text
    assert screen.send("y") == NOTHING


def test_the_status_is_shown_with_its_age_while_the_enemies_are_read():
    screen = Screen()
    assert "not looked at yet" in screen.text
    screen.page.status = WarNow(AT - 600, WarState.BATTLE, Part.WATCHING, 80_000)
    screen.paint()
    assert "Battle day, 22 h 3 min left  (seen 10 min ago)" in screen.text
    assert NOT_IN_WAR in screen.text


def test_what_was_not_read_is_said_and_not_guessed():
    war = enemies(phase=ListPhase.BATTLE)
    for status in (None, WarNow(AT, WarState.BATTLE)):
        screen = Screen(war)
        screen.page.status = status
        screen.paint()
        assert PART_UNKNOWN in screen.text and NOT_IN_WAR not in screen.text
        # The bot only looks for the base: so it may still be chosen.
        assert screen.send("4", "\r", "y") == PageOrder(Act.PICK, 4)


@pytest.mark.parametrize(
    ("status", "why"),
    [
        (WarNow(AT, WarState.BATTLE, Part.WATCHING, 80_000), NOT_IN_WAR),
        (WarNow(AT, WarState.UNKNOWN, Part.WATCHING), NOT_IN_WAR),
        (WarNow(AT, WarState.NO_WAR), NO_WAR),
    ],
)
def test_the_list_missed_the_words_but_another_job_read_them(status, why):
    screen = Screen(enemies(phase=ListPhase.BATTLE))
    screen.page.status = status
    screen.paint()
    assert why in screen.texts and screen.painted.hits == {}
    screen.send(Click(5, 9))
    assert screen.page.asking is None
    assert screen.send("4", "\r", "y") == NOTHING and WHY_NOT[why] in screen.text


def test_the_window_gets_a_word_for_a_refused_choice():
    """Also before it knows the sentence itself: silence would look like a dead button."""
    for why in WHY_NOT:
        assert english(refusal(why)).strip() == "No result."


# -- the plan for a friend ---------------------------------------------------------------------


@pytest.mark.parametrize("war", [None, enemies(), enemies(**OUT)])
def test_everybody_can_ask_for_the_plan_of_a_friend(war):
    screen = Screen()
    screen.page.show(war)
    screen.paint()
    assert "[F]" in screen.text
    screen.send("f")
    assert "OUR war map" in screen.text and screen.painted.hits == {}
    assert screen.send("r", "w", "f") == NOTHING
    assert screen.send("1", "2", "\r") == NOTHING
    assert "No. 12 against which ENEMY" in screen.text and "bot stops for it" in screen.text
    # Alone it is the plan that was made last.
    assert screen.send("\r") == PageOrder(Act.FRIEND, 12)
    assert screen.send("f", "1", "2", "\r", "9", "\r") == PageOrder(Act.FRIEND, 12, 9)
    screen.send("f", "9", "9", "\r")
    assert "no member no. 99" in screen.text
    assert screen.send("f", "3", "\r", "9", "9", "\r") == NOTHING
    assert "no enemy no. 99" in screen.text


@pytest.mark.parametrize("complete", [True, False])
def test_an_enemy_that_a_whole_list_does_not_have(complete):
    screen = Screen(enemies(complete=complete))
    order = screen.send("f", "3", "\r", "4", "9", "\r")
    assert order == (NOTHING if complete else PageOrder(Act.FRIEND, 3, 49))


@pytest.mark.parametrize("member", [None, 12])
def test_the_questions_fit_into_the_narrowest_window(member):
    screen = Screen(enemies(), size=(MIN_WIDTH + 1, MIN_HEIGHT))
    screen.send("f", *([] if member is None else ["1", "2", "\r"]))
    assert len(screen.texts) <= MIN_HEIGHT and "[Esc]" in screen.texts[-1]
    assert (member is None) or "ENEMY number?" in screen.text


def test_esc_leaves_the_question_for_the_friend_step_by_step():
    screen = Screen(enemies())
    screen.send("f", "4", ESC)
    assert "OUR war map" in screen.text
    screen.send("4", "\r", "5", ESC)
    assert "ENEMY" in screen.text and "Enter: _" in screen.text
    screen.send(ESC)
    assert "OUR war map" in screen.text
    screen.send(ESC)
    assert "OUR war map" not in screen.text
    # The number is that of an enemy again.
    screen.send("4", "\r")
    assert screen.page.asking == 4
    screen.send("n", "f")
    assert screen.send(CTRL_C) == PageOrder(Act.BACK)


def test_a_long_plan_is_scrolled_and_closed():
    screen = Screen(enemies())
    screen.page.show_plan(3, tuple(f"Step {n}. " + "word " * 30 for n in range(40)))
    screen.paint()
    assert "Our member no. 3" in screen.text and "Step 0." in screen.text
    assert "Step 39." not in screen.text and screen.painted.hits == {}
    screen.send(Nav.END)
    assert "Step 39." in screen.text and len(screen.texts) <= SIZE[1]
    assert screen.send(Wheel(-99), "4", "\r", "r", "f") == NOTHING
    assert "Step 0." in screen.text
    assert screen.send(ESC) == NOTHING
    assert "Beispiel 1" in screen.text and screen.page.plan == ()


PLAN = {
    "friend": True,
    "member": 3,
    "enemy": 9,
    "made_at": AT - 600,
    "lines": ["Army: x", "bad[2J"],
}


def test_the_plan_of_the_last_job_is_shown_for_its_member_only(tmp_path, monkeypatch):
    monkeypatch.setattr(war_friend.importlib.util, "find_spec", lambda _name: None)
    path = tmp_path / war_friend.PLAN_FILE
    path.write_text(json.dumps(PLAN), encoding="utf-8")
    assert friend_plan(tmp_path, 3, AT) == (NOT_YET,)
    monkeypatch.setattr(war_friend.importlib.util, "find_spec", lambda _name: object())
    assert friend_plan(tmp_path, 3, AT) == (
        "Against enemy no. 9, made 10 min ago.", "Army: x", "bad [2J",
    )  # fmt: skip
    other = friend_plan(tmp_path, 4, AT)
    assert "no plan for our member no. 4" in other[0] and "enemy base" in other[1]


def test_only_the_plan_that_was_asked_for_is_the_answer(tmp_path):
    path = tmp_path / war_friend.PLAN_FILE
    path.write_text(json.dumps(PLAN), encoding="utf-8")
    assert saved_plan(tmp_path, 3, AT, enemy=9, since=AT - 600)
    assert saved_plan(tmp_path, 3, AT, enemy=8) == saved_plan(tmp_path, 3, AT, since=AT) == ()


@pytest.mark.parametrize(
    "change",
    [
        {"lines": []}, {"lines": [1]}, {"lines": "x"}, {"enemy": 0}, {"made_at": "x"},
        # A plan for the user himself.
        {"friend": False}, {"friend": None},
    ],
)  # fmt: skip
def test_a_damaged_plan_is_no_plan(tmp_path, monkeypatch, change):
    monkeypatch.setattr(war_friend.importlib.util, "find_spec", lambda _name: object())
    assert "no plan" in friend_plan(tmp_path, 3, AT)[0]
    path = tmp_path / war_friend.PLAN_FILE
    path.write_text(json.dumps({**PLAN, **change}), encoding="utf-8")
    assert "no plan" in friend_plan(tmp_path, 3, AT)[0]


# -- the page beside a bot ---------------------------------------------------------------------


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_a_war_we_only_watch_does_not_stop_the_bot(rig, monkeypatch):
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    text = rig.key("3")
    assert NOT_IN_WAR in text and "Battle day" in text and OTHER_ACCOUNT in text
    assert read_request(rig.directory) is None and rig.started == []
    assert rig.desk.stage is Stage.READY
    monkeypatch.setattr(
        "cocbot.panel_clan.friend_plan", lambda _dir, number, _now: (f"Plan {number}",)
    )
    assert "Plan 7" in rig.key("f", "7", "\r", "\r")
    assert rig.panel.view.status is RunStatus.RUNNING and read_request(rig.directory) is None
    rig.key(ESC, ESC)
    assert rig.desk.page is None and read_request(rig.directory) is None
    # Reading again needs the game: then the bot is stopped as always.
    assert "bot stops for it" in rig.key("3", "r") and read_request(rig.directory) is None
    assert "the bot goes on" in rig.key("n") and read_request(rig.directory) is None
    rig.key("r", "y")
    assert read_request(rig.directory).action is ControlAction.STOP
    assert rig.desk.stage is Stage.STOPPING and rig.started == []
    assert OTHER_ACCOUNT not in rig.screen.text
    rig.bot_ends()
    assert rig.started == [["war", "--list"]] and rig.desk.earlier is not None


@pytest.mark.parametrize("shows", [False, True])
def test_a_window_that_cannot_say_why_reads_the_list_as_before(rig, monkeypatch, shows):
    """Its page would be empty, without a word."""
    rig.desk._mouse = lambda _on: False  # the window, or a terminal that only prints
    monkeypatch.setattr(panel_clan, "WINDOW_SHOWS_STATUS", shows)
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    text = rig.key("3")
    assert NOT_IN_WAR in text
    if shows:
        assert rig.desk.stage is Stage.READY and read_request(rig.directory) is None
        return
    assert read_request(rig.directory).action is ControlAction.STOP
    rig.bot_ends()
    assert rig.started == [["war", "--list"]]


@pytest.mark.parametrize(
    "look",
    [
        replace(WATCHING, spectator=None),
        replace(WATCHING, phase=WarPhase.ENDED),
        replace(WATCHING, left_s=None),
        replace(WATCHING, left_s=1),
    ],
)
def test_anything_less_certain_is_read_again(rig, look):
    save_now(rig.directory, look, None, rig.world.now - 5)
    rig.key("3")
    assert rig.started == [["war", "--list"]]


def test_the_list_of_the_same_visit_comes_with_the_status(rig):
    rig.key("3")
    rig.listed()
    rig.key(ESC)
    save_now(rig.directory, WATCHING, None, rig.world.now)
    assert "Gegner4" in rig.key("3")
    rig.key(ESC)
    save_now(rig.directory, WATCHING, None, rig.world.now + SAME_VISIT_S)
    rig.world.now += SAME_VISIT_S + 60
    assert "Gegner4" not in rig.key("3")


def test_a_choice_that_the_window_sends_all_the_same_is_refused(rig):
    rig.key("3")
    war = rig.listed()
    rig.desk.page.show(WarList(**{**vars(war), "spectator": True}))
    rig.panel.war(PageOrder(Act.PICK, 4))
    assert "cannot choose a target" in rig.look()
    assert read_pick(rig.directory) is None and len(rig.started) == 1


def test_a_status_that_is_newer_than_the_list_refuses_too(rig):
    rig.key("3")
    rig.listed()
    rig.key("4", "\r", "y")
    save_now(rig.directory, WATCHING, None, rig.world.now)
    rig.looked()
    first = read_pick(rig.directory)
    assert NOT_IN_WAR in rig.screen.text
    rig.panel.war(PageOrder(Act.PICK, 5))
    assert read_pick(rig.directory) == first and len(rig.started) == 2


# -- the job behind the plan -------------------------------------------------------------------


@pytest.fixture
def planner(monkeypatch):
    monkeypatch.setattr(war_friend.importlib.util, "find_spec", lambda _name: object())


def made(rig, **more) -> None:
    plan = {**PLAN, "made_at": rig.world.now, "lines": ["Army: Dragons"], **more}
    (rig.directory / war_friend.PLAN_FILE).write_text(json.dumps(plan), encoding="utf-8")


def test_a_plan_stops_the_bot_reads_both_and_is_shown(rig, planner):
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    text = rig.key("3", "f", "3", "\r", "9", "\r")
    assert "it makes the plan" in text and "enemies ..." not in text
    assert read_request(rig.directory).action is ControlAction.STOP and rig.started == []
    text = rig.bot_ends()
    assert rig.started == [["war", "--friend", "3", "--target", "9"]]
    assert "Nothing is attacked" in text
    rig.job_runs()
    made(rig)
    text = rig.job_ends()
    assert "Army: Dragons" in text and "Against enemy no. 9" in text
    # The bot goes on only when the user says so; the next [R] reads the enemies.
    assert len(rig.started) == 1 and "[W]" in rig.key(ESC)
    rig.key("r")
    assert rig.started[1:] == [["war", "--list"]]


@pytest.mark.parametrize("more", [None, {"enemy": 8}, {"friend": False}, {"made_at": 5.0}])
def test_a_job_without_its_plan_says_so_and_shows_no_other(rig, planner, more):
    rig.key("3")
    rig.listed()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    if more is not None:
        made(rig, **more)
    text = rig.job_ends("unknown")
    assert "No result." in text and "Dragons" not in text and "Gegner4" in text


def test_a_way_home_that_failed_stands_above_the_plan(rig, planner):
    rig.key("3")
    rig.listed()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    made(rig)
    text = rig.job_ends("stuck")
    assert text.index("look at the game") < text.index("Army: Dragons")


def test_a_planner_that_still_thinks_is_no_other_bot(rig, planner):
    rig.key("3")
    rig.listed()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    rig.world.state(Phase.STOPPED, war=True, attack=False, reason="war:done")
    rig.world.locked = True
    rig.look()
    rig.world.now += FOREIGN_AFTER_S
    assert "Another copy" not in rig.look() and rig.desk.stage is Stage.PLAN
    made(rig)
    rig.world.locked = False
    assert "Army: Dragons" in rig.look()


def test_a_game_that_stays_taken_ends_the_wait(rig, planner):
    rig.key("3")
    rig.listed()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    rig.world.state(Phase.STOPPED, war=True, attack=False, reason="war:done")
    rig.world.locked = True
    rig.look()
    rig.world.now += FOREIGN_AFTER_S
    rig.look()
    rig.world.now += THINK_S
    assert "Another copy of the bot is using the game." in rig.look()
    assert rig.desk.stage is Stage.READY


@pytest.mark.parametrize("more", [{}, {"enemy": 8}])
def test_after_a_plan_no_base_is_said_to_be_open(rig, planner, more):
    rig.key("3")
    rig.listed()
    rig.key("4", "\r", "y")
    assert "No. 4 is found" in rig.looked()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    made(rig, **more)
    rig.job_ends()
    text = rig.key(ESC) if not more else rig.key("5")
    assert rig.desk.page is not None and "Gegner4" in text and "is found" not in text


def test_the_day_before_the_battle_the_plan_may_fail(tmp_path):
    screen = Screen(enemies(), size=(MIN_WIDTH + 1, MIN_HEIGHT))
    screen.page.status = WarNow(AT, WarState.PREPARATION, Part.WATCHING, 9000)
    screen.send("f", "3", "\r")
    assert "Bot stops; may fail before battle day." in screen.texts


def test_reading_again_asks_only_beside_a_bot(rig):
    save_now(rig.directory, WATCHING, None, rig.world.now)
    rig.key("3")
    rig.key("r")
    assert rig.started == [["war", "--list"]]


def test_a_click_answers_whether_the_bot_may_stop(rig):
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    rig.key("3", "r")
    rig.key(Click(2, rig.screen.row("[Y] yes")))
    assert read_request(rig.directory).action is ControlAction.STOP


def test_leaving_while_the_plan_is_made_ends_the_job(rig, planner):
    rig.key("3")
    rig.listed()
    rig.key("f", "3", "\r", "9", "\r")
    rig.job_runs()
    rig.key(ESC)
    rig.look()
    assert read_request(rig.directory).action is ControlAction.STOP and rig.desk.page is None


def test_without_the_planner_nothing_stops(rig, monkeypatch):
    monkeypatch.setattr(war_friend.importlib.util, "find_spec", lambda _name: None)
    rig.bot()
    save_now(rig.directory, WATCHING, None, rig.world.now)
    assert NOT_YET in rig.key("3", "f", "3", "\r", "9", "\r")
    assert rig.started == [] and read_request(rig.directory) is None
