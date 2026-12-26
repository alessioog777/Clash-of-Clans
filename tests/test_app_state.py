"""What the window shows and what its buttons order."""

import json
from datetime import datetime

import pytest
from test_panel import NOW
from test_panel_clan import FARM, Rig

from cocbot.app_history import AppStatus
from cocbot.app_orders import BadOrder, carry_out
from cocbot.app_state import snapshot
from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.panel_keys import Ask
from cocbot.panel_run import FOREIGN_AFTER_S, HARD_STOP_S, Mode
from cocbot.updates import Updater
from cocbot.war_files import read_pick
from cocbot.war_look import WarLook, WarPhase, WarScreen
from cocbot.war_status import save_now

WATCHING = WarLook(WarScreen.MAP_OWN, WarPhase.BATTLE, True, (), 50_000)


def made(folder, **more) -> Rig:
    rig = Rig(folder, **more)
    rig.panel.status = AppStatus()
    return rig


@pytest.fixture
def rig(tmp_path):
    return made(tmp_path)


def shown(rig) -> dict:
    state = snapshot(rig.panel, datetime.fromtimestamp(rig.world.now))
    return json.loads(json.dumps(state))


def order(rig, **what) -> dict:
    rig.world.now += 1
    carry_out(rig.panel, what)
    return shown(rig)


def card(state, mode):
    return next(each for each in state["cards"] if each["mode"] == mode)


# -- the state -----------------------------------------------------------------------------


def test_a_stopped_bot(rig):
    state = shown(rig)
    assert (state["status"], state["title"]) == ("stopped", "What should the bot do?")
    assert "Pick a card" in state["sub"]
    assert [each["title"] for each in state["cards"]] == [
        "Village Care", "Home Farm", "Night Farm", "Home + Night Farm", "Single Attack",
        "Night Attack", "Clan War", "Ranked (coming later)",
    ]  # fmt: skip
    *modes, ranked = state["cards"]
    assert not any(each["active"] or each["ask"] or each["locked"] for each in modes)
    assert ranked["locked"] and not ranked["active"]
    assert state["controls"]["toggle"] is None and state["controls"]["stop"] is False
    assert state["problem"] is None and state["war"] is None
    assert state["storages"] == [] and state["builders"] is None and state["gems"] == ""


def test_a_running_bot_with_its_storages_and_attacks(rig):
    at = datetime.fromtimestamp(NOW + 2).strftime("%Y-%m-%d %H:%M:%S,000")
    lines = [
        "event=resources gold=9000000 elixir=250000 dark_elixir=1000 gems=5",
        "event=menu_paid builders=1/5",
        "event=attack_result stars=2 percent=70 gold=1200000 elixir=1000 dark_elixir=10",
        "event=attack_end committed=True",
        "event=scout_enemy number=3",
    ]
    (rig.directory / "cocbot.log").write_text(
        "".join(f"{at} INFO cocbot.x: {line}\n" for line in lines), encoding="utf-8"
    )
    rig.panel._capacity = {"gold": 12_000_000, "elixir": 0, "dark_elixir": 500}
    rig.bot()
    rig.world.now += 10
    state = shown(rig)
    assert state["title"] == "Searching for an opponent (3 villages seen)"
    assert state["sub"].startswith("For ")
    assert card(state, "farm")["active"] and not card(state, "farm")["ask"]
    assert card(state, "care")["ask"] and card(state, "war")["ask"]
    assert [each["share"] for each in state["storages"]] == [75, None, 100]
    assert state["builders"] == {"free": 1, "total": 5}
    today = state["stats"]["today"]
    assert (today["attacks"], today["average"], today["percent"]) == (1, "2.0", 70)
    assert state["run"]["attacks"] == "1" and state["run"]["gold"] == "1.2M"
    assert state["activity"][0]["kind"] == "attack"
    assert "+10 Dark Elixir" in state["activity"][0]["text"] and state["gems"] == "5"
    assert "keeps running in the background" in state["footer"]


@pytest.mark.parametrize(
    ("reason", "level", "words"),
    [
        ("WindowNotFound: no game window", "error", "game is not open"),
        ("SessionLocked: x", "warn", "locked"),
        ("WindowMinimized: x", "warn", "could not see"),
        ("WatchdogGaveUp: x", "error", "gave up"),
        ("VisionError: cannot find the thing", "error", "ran into a problem"),
        ("war:stuck", "error", "way home"),
    ],
)
def test_an_error_becomes_a_plain_sentence(rig, reason, level, words):
    rig.world.state(Phase.STOPPED, reason=reason, war=reason.startswith("war:"))
    rig.panel.refresh()
    state = shown(rig)
    assert state["problem"]["level"] == level and words in state["problem"]["title"]
    assert "the thing" not in json.dumps(state) and "Error" not in json.dumps(state)


def test_a_clean_stop_is_no_problem_but_a_crash_and_a_foreign_bot_are(rig):
    rig.world.state(Phase.STOPPED, reason="control")
    rig.panel.refresh()
    assert shown(rig)["problem"] is None and "Stopped cleanly" in shown(rig)["last"]
    rig.world.state(Phase.RUNNING)
    rig.world.locked = False
    rig.panel.refresh()
    assert "unexpectedly" in shown(rig)["problem"]["title"]
    rig.world.locked, rig.world.alive = True, False
    rig.panel.refresh()
    rig.world.now += FOREIGN_AFTER_S
    rig.panel.refresh()
    state = shown(rig)
    assert state["status"] == "foreign" and state["problem"]["level"] == "warn"
    assert all(each["locked"] and not each["own"] for each in state["cards"][:-1])


# -- the orders ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "mode"), [("care", Mode.CARE), ("farm", Mode.FARM), ("night", Mode.NIGHT)]
)
def test_a_card_starts_its_mode(rig, name, mode):
    state = order(rig, do="mode", mode=name)
    assert rig.started == [["run", *mode.flags(army=True)]]
    assert card(state, name)["active"] and state["status"] == "starting"


def test_another_card_stops_first_and_then_starts(rig):
    rig.bot()
    state = order(rig, do="mode", mode="care")
    assert read_request(rig.directory).action is ControlAction.STOP
    assert card(state, "care")["next"] and "then it switches to Village Care" in state["pending"]
    assert state["message"] == ""  # it would say the same
    assert state["controls"]["stop_label"] == "Just stop"
    assert "The switch still happens" in state["footer"]
    rig.bot_ends()
    assert rig.started == [["run", *Mode.CARE.flags(army=True)]]


def test_pause_go_on_and_stop(rig):
    rig.bot()
    assert shown(rig)["controls"]["toggle"] == "pause"
    order(rig, do="pause")
    assert read_request(rig.directory).action is ControlAction.PAUSE
    rig.bot(Phase.PAUSED)
    state = shown(rig)
    assert state["title"] == "Taking a break" and state["controls"]["toggle_label"] == "Carry on"
    first = read_request(rig.directory)
    # The click of a page that still showed "Pause" does not switch it back on.
    assert "Something changed" in order(rig, do="pause")["message"]
    assert read_request(rig.directory) == first
    order(rig, do="resume")
    assert read_request(rig.directory).action is ControlAction.RESUME
    state = order(rig, do="stop")
    assert read_request(rig.directory).action is ControlAction.STOP
    assert state["controls"]["stop"] is False
    assert state["controls"]["toggle_label"] == "Keep running"


def test_a_hard_stop_only_when_it_is_overdue(rig):
    rig.bot()
    order(rig, do="stop")
    assert "reacts again" in order(rig, do="hard_stop")["message"]
    assert rig.world.ended == []
    rig.world.now += HARD_STOP_S
    rig.panel.refresh()
    assert shown(rig)["controls"]["hard_stop"] and shown(rig)["problem"]["level"] == "error"
    order(rig, do="hard_stop")
    assert [pid for pid, _ in rig.world.ended] == [77] and rig.panel.ask is Ask.NONE


@pytest.mark.parametrize("works", [True, False])
def test_a_hard_stop_on_the_enemy_page_starts_no_job(rig, works):
    rig.bot()
    order(rig, do="mode", mode="war")
    order(rig, do="hard_stop")  # it is not overdue: the page stays
    assert shown(rig)["war"] is not None and rig.world.ended == []
    rig.world.now += HARD_STOP_S
    rig.panel.refresh()

    def ends(_pid):
        if works:
            rig.world.state(Phase.RUNNING, run_id=rig.run.run_id)
            rig.world.locked = False
        return works

    rig.world.runs.hard_stop = ends
    state = order(rig, do="hard_stop")
    assert rig.started == [] and state["war"] is None
    assert ("The bot was ended" if works else "did not work") in state["message"]


def test_a_stop_for_an_update_can_become_a_real_one(rig):
    updater = Updater(rig.world.runs, rig.directory, "1.0.0", clock=lambda: rig.world.now)
    rig.panel._updater = updater
    updater._found = "1.0.1"
    rig.bot()
    rig.look()
    state = shown(rig)
    assert "new version" in state["pending"] and state["message"] == ""
    assert state["controls"]["stop"] and state["controls"]["toggle"] is None
    assert "the bot keeps running" in state["footer"]
    state = order(rig, do="stop")
    assert "then it stops" in state["pending"] and not state["controls"]["stop"]
    assert not (rig.directory / "resume.json").exists()
    rig.bot_ends()
    assert rig.panel.updating and not (rig.directory / "resume.json").exists()


@pytest.mark.parametrize(
    "bad",
    [{}, {"do": 1}, {"do": "leave"}, {"do": "mode"}, {"do": "mode", "mode": "x"},
     {"do": "mode", "mode": ["farm"]}],
)  # fmt: skip
def test_nothing_else_is_an_order(rig, bad):
    with pytest.raises(BadOrder):
        carry_out(rig.panel, bad)
    assert rig.started == []


# -- the clan war --------------------------------------------------------------------------


def test_the_user_picks_an_enemy_and_the_bot_never_does(rig):
    rig.bot()
    state = order(rig, do="mode", mode="war")
    assert "finishes up" in state["war"]["busy"] and state["war"]["bases"] == []
    rig.bot_ends()
    assert rig.started == [["war", "--list"]] and "Reading" in shown(rig)["war"]["busy"]
    war = rig.listed()
    state = shown(rig)["war"]
    assert state["busy"] == "" and state["list_id"] == war.list_id
    assert state["bases"][3] == {"number": 4, "name": "Gegner4", "stars": 2}
    assert read_pick(rig.directory) is None and len(rig.started) == 1
    # A list that is not the one on the screen, a base that is not in it.
    assert "list is new" in order(rig, do="war_pick", number=4, list_id="0" * 32)["war"]["message"]
    order(rig, do="war_pick", number=40, list_id=war.list_id)
    assert read_pick(rig.directory) is None
    state = order(rig, do="war_pick", number=4, list_id=war.list_id)
    pick = read_pick(rig.directory)
    assert pick.number == 4 and rig.started[1:] == [["war", "--target", pick.id]]
    assert "no. 4" in state["war"]["busy"] and state["war"]["looking_for"] == 4
    # A second click while the bot looks for it.
    order(rig, do="war_pick", number=5, list_id=war.list_id)
    assert read_pick(rig.directory) == pick
    rig.looked()
    state = shown(rig)["war"]
    assert "No. 4 is found" in state["message"] and state["looking_for"] is None
    assert state["go_on"] == "Home Farm"
    order(rig, do="go_on")
    assert rig.started[2:] == [["run", *FARM.split()]] and shown(rig)["war"] is None


@pytest.mark.parametrize("bad", [{}, {"number": True}, {"number": "4"}, {"number": 4}])
def test_a_pick_names_its_base_and_its_list(rig, bad):
    order(rig, do="mode", mode="war")
    rig.listed()
    with pytest.raises(BadOrder):
        carry_out(rig.panel, {"do": "war_pick", **bad})
    assert read_pick(rig.directory) is None


def test_the_other_buttons_rest_while_the_enemies_are_open(rig):
    order(rig, do="mode", mode="war")
    rig.listed()
    order(rig, do="mode", mode="farm")
    assert rig.started == [["war", "--list"]]
    order(rig, do="war_reload")
    assert rig.started == [["war", "--list"]] * 2
    rig.listed()
    assert order(rig, do="war_back")["war"] is None
    order(rig, do="war_back")  # a second click
    assert len(rig.started) == 2


def test_a_war_we_only_watch_opens_beside_the_bot_and_says_why(rig):
    rig.bot()
    assert card(shown(rig), "war")["ask"]
    save_now(rig.directory, WATCHING, None, rig.world.now)
    assert not card(shown(rig), "war")["ask"]  # nothing stops, so there is nothing to ask
    state = order(rig, do="mode", mode="war")
    war = state["war"]
    assert war["busy"] == "" and war["beside"] and war["bases"] == []
    assert war["no_target"] == "You cannot choose a target."
    assert "Battle day" in war["status"] and "not in this war" in war["status"]
    assert read_request(rig.directory) is None and "keeps running" in state["footer"]
    assert war["ask_reload"]
    # A page that showed no bot yet has not asked.
    assert "Something changed" in order(rig, do="war_reload")["war"]["message"]
    assert read_request(rig.directory) is None
    state = order(rig, do="war_reload", asked=True)
    assert read_request(rig.directory).action is ControlAction.STOP
    assert not state["war"]["ask_reload"]


def test_who_only_watches_can_ask_for_a_friend_but_not_choose(rig, monkeypatch):
    monkeypatch.setattr("cocbot.panel_clan.can_plan", lambda: True)
    monkeypatch.setattr("cocbot.panel_clan.friend_plan", lambda _dir, n, _now: (f"Plan {n}",))
    order(rig, do="mode", mode="war")
    save_now(rig.directory, WATCHING, None, rig.world.now)
    war = rig.listed()
    state = order(rig, do="war_pick", number=4, list_id=war.list_id)["war"]
    assert state["message"] == "You cannot choose a target." and not state["beside"]
    assert read_pick(rig.directory) is None and len(rig.started) == 1
    assert order(rig, do="war_friend", number=7)["war"]["plan"] == ["Plan 7"]
    assert order(rig, do="war_plan_close")["war"]["plan"] == []
    state = order(rig, do="war_friend", number=7, enemy=9, hall=15)["war"]
    assert "Nothing is attacked" in state["busy"] and state["plan"] == []
    assert rig.started[1:] == [["war", "--friend", "7", "--target", "9", "--hall", "15"]]


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"number": 0},
        {"number": "7"},
        {"number": 7, "enemy": 51},
        {"number": True},
        {"number": 7, "enemy": 9, "hall": 20},
        {"number": 7, "enemy": 9, "hall": "15"},
    ],
)
def test_a_plan_needs_numbers_of_the_map(rig, bad):
    order(rig, do="mode", mode="war")
    rig.listed()
    with pytest.raises(BadOrder):
        carry_out(rig.panel, {"do": "war_friend", **bad})


def test_a_war_job_that_fails_shows_no_raw_error(rig):
    order(rig, do="mode", mode="war")
    rig.job_runs()
    rig.world.state(Phase.STOPPED, war=True, attack=False,
                    reason="WindowNotFound: no game window titled 'Clash' found")  # fmt: skip
    rig.world.child.code = 0
    rig.look()
    state = shown(rig)
    assert "not open" in state["problem"]["title"] and state["war"]["message"] == ""
    # The game is taken by another program afterwards: another banner, the old text.
    rig.world.locked, rig.world.alive = True, False
    rig.look()
    rig.world.now += FOREIGN_AFTER_S
    rig.look()
    state = shown(rig)
    assert "did not work" in state["war"]["message"]
    assert "titled" not in json.dumps(state)


def test_going_back_takes_the_stop_back(rig):
    rig.bot()
    state = order(rig, do="mode", mode="war")
    assert "the bot carries on" in state["footer"]
    order(rig, do="war_back")
    assert read_request(rig.directory).action is ControlAction.RESUME


def test_a_dry_run_has_no_clan_war(tmp_path):
    rig = made(tmp_path, desk=False)
    war = card(shown(rig), "war")
    assert "trial run" in war["locked"] and war["own"]
    assert not card(shown(rig), "farm")["own"]
    order(rig, do="mode", mode="war")
    assert rig.started == []
