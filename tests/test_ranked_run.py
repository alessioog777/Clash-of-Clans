"""``cocbot run --ranked`` against a model of the game: only what the user asked for, every
battle to its end, and never a second one by mistake."""

import json

import pytest
from frames import shipped_scout_layout, texture
from ranked_rig import RankedRig, RankedSim, wire
from scout_rig import RECTS

from cocbot.attack_tap import BUDGETS
from cocbot.control_files import RANKED_ENDS
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.ranked_look import RankedArmy
from cocbot.ranked_run import TRIES
from cocbot.ranked_search import RankedSearch
from cocbot.ranked_status import FILE, read_status
from cocbot.ranked_tap import FORBIDDEN, ranked_buttons
from cocbot.scout_layout import contains


@pytest.fixture
def rig(config, clock, tmp_path, monkeypatch):
    def make(once=False, **kwargs) -> RankedRig:
        sim = RankedSim(clock, **kwargs)
        wire(monkeypatch, sim)
        return RankedRig(config.scout, sim, clock, tmp_path, once)

    return make


def test_every_attack_that_is_left_is_made(rig):
    r = rig(used=1, total=3)
    assert r.run() == "done"
    assert r.sim.fights == 2
    r.clean()
    status = r.status
    assert (status.used, status.total, status.end) == (3, 3, "done")
    assert len(status.attacks) == 2 and all(a.stars is not None for a in status.attacks)
    assert all(a.finished for a in status.attacks)
    assert "ranked_scout" in r.saved and "ranked_result" in r.saved


def test_the_whole_army_is_laid_down_and_the_battle_ends_by_itself(rig):
    r = rig(once=True)
    r.tick()
    assert r.sim.fights == 1 and {unit for unit, _ in r.sim.deployed} >= {
        "barbarian_king", "archer_queen", "grand_warden", "pekka", "archer",
    }  # fmt: skip
    assert not any(tap.kind == "speed" for tap in r.result.taps)
    r.clean()


def test_exactly_one(rig):
    r = rig(once=True, total=5)
    assert r.run() == "done"
    assert (r.sim.fights, r.status.used, len(r.status.attacks)) == (1, 1, 1)
    r.clean()


@pytest.mark.parametrize(
    ("change", "end"),
    [
        ({"signed_up": False}, "not_signed_up"),
        ({"used": 2}, "none_left"),
        ({"unreadable": True}, "not_open"),
        ({"army": RankedArmy((3, 4), (340, 340), (11, 11))}, "army_not_full"),
        ({"army": RankedArmy((4, 4), None, (11, 11))}, "army_not_full"),
        ({"plain_window": True}, "not_ranked"),
    ],
)
def test_what_forbids_a_battle_is_said_and_nothing_is_committed(rig, change, end):
    r = rig()
    for name, value in change.items():
        setattr(r.sim, name, value)
    assert r.run() == end and end in RANKED_ENDS
    assert r.sim.fights == 0 and r.sim.state == "village"
    r.clean()
    assert r.status.end == end and r.status.reason and not r.status.attacks


def test_the_army_is_empty_after_the_first_attack(rig):
    r = rig(total=3)
    r.tick()
    r.sim.army = RankedArmy((4, 4), (20, 340), (0, 11))
    assert r.run() == "army_not_full"
    assert r.sim.fights == 1 and len(r.status.attacks) == 1
    r.clean()


def test_an_attack_the_game_does_not_count_is_the_last_one(rig):
    r = rig(total=5)
    r.sim.forgets = True
    assert r.run() == "unsure" and r.sim.fights == 1
    r = rig(once=True, total=5)
    r.sim.forgets = True
    assert r.run() == "unsure" and r.sim.fights == 1


@pytest.mark.parametrize("total", [1, 5])
def test_an_attack_that_seemed_ignored_but_was_counted_is_the_last_one(rig, monkeypatch, total):
    r = rig(once=True, total=total)
    real, lost = r.sim.tap, []

    def tap(point):
        if r.sim.state != "army_window" or point.y < 590 or len(lost) == 2:
            return real(point)
        r.sim._settle()
        r.sim.used += not lost
        lost.append(point)

    monkeypatch.setattr(r.sim, "tap", tap)
    assert r.run() == "unsure" and len(lost) == 2
    assert (r.sim.fights, r.sim.used, r.sim.state) == (0, 1, "village")
    assert "counts 1 used attacks, not 0" in r.status.reason
    r.clean()


def test_a_card_that_cannot_be_read_after_the_last_battle_says_only_that(rig):
    r = rig(once=True, total=5)
    r.tick()
    r.sim.unreadable = True
    assert r.run() == "count_unread" and r.sim.fights == 1
    assert r.status.attacks[0].finished
    r.clean()


def test_an_army_that_was_not_set_ends_the_run_before_the_attack(rig):
    r = rig()
    r.not_ready = "the tab did not open"
    assert r.run() == "no_battle" and r.sim.taps == []
    assert r.status.attacks == [] and r.status.reason.endswith("the tab did not open")


def test_a_stop_before_the_attack_goes_home_and_one_after_it_waits(rig):
    r = rig()
    r.halt = True
    r.tick()
    assert r.sim.fights == 0 and r.sim.state == "village" and r.routine.ended == ""
    r.halt = False
    assert r.run() == "done" and r.sim.fights == 2
    r.clean()


@pytest.mark.parametrize("state", ["searching", "battle", "fighting", "popup", "result"])
def test_a_battle_that_is_cut_off_is_watched_to_its_end_and_never_repeated(rig, state):
    r = rig(total=5)
    r.sim.popups = [40.0]
    r.sim.interrupt_screenshot_in = state
    with pytest.raises(KeyboardInterrupt):
        r.tick()
    assert r.sim.state == "village"
    assert r.run() == "interrupted" and r.sim.fights == 1
    assert len(r.status.attacks) == 1 and not r.status.attacks[0].finished
    r.clean()


def test_an_interruption_on_the_way_in_goes_home(rig):
    r = rig()
    r.sim.interrupt_screenshot_in = "army_window"
    with pytest.raises(KeyboardInterrupt):
        r.tick()
    assert (r.sim.state, r.sim.fights, r.routine.ended) == ("village", 0, "")
    r.clean()


def test_a_session_locked_in_the_battle_ends_the_run_and_before_it_does_not(rig, monkeypatch):
    r = rig()
    look, at = r.sim.screenshot, ["army_window"]

    def screenshot():
        frame = look()
        if at and r.sim.state == at[0]:
            at.pop()
            raise SessionLocked("locked")
        return frame

    monkeypatch.setattr(r.sim, "screenshot", screenshot)
    with pytest.raises(SessionLocked):
        r.tick()
    assert r.routine.ended == ""
    r.sim._enter("village")
    at.append("fighting")
    with pytest.raises(SessionLocked):
        r.tick()
    assert r.routine.ended == "interrupted" and r.sim.fights == 1


def test_one_picture_that_fails_after_the_start_does_not_waste_the_attack(rig):
    r = rig(once=True)
    r.sim.fail_in = "battle"
    assert r.run() == "done" and r.sim.fights == 1 and r.sim.deployed
    r.clean()


def test_an_attack_tap_that_reports_an_error_is_looked_at_and_not_repeated(rig, monkeypatch):
    r = rig(once=True)
    real, failed = r.sim.tap, []

    def tap(point):
        window = r.sim.state == "army_window"
        real(point)
        if window and not failed:
            failed.append(point)
            raise BotError("no answer")

    monkeypatch.setattr(r.sim, "tap", tap)
    assert r.run() == "done" and r.sim.fights == 1 and failed
    r.clean()


def test_a_battle_somebody_else_has_started_is_fought_and_counted(rig, monkeypatch):
    r = rig(once=True)
    looks = []

    def look_army(frame):
        if r.sim.state == "army_window":
            looks.append(1)
            if len(looks) == 3:
                r.sim.fights, r.sim.used = 1, 1
                r.sim._enter("searching")
        return RankedSim.look_army(r.sim, frame)

    for module in ("ranked_search", "ranked_tap"):
        monkeypatch.setattr(f"cocbot.{module}.ranked_army", look_army)
    assert r.run() == "done" and r.sim.fights == 1 and len(r.status.attacks) == 1
    r.clean()


def test_an_enemy_screen_nobody_knows_is_saved_and_waited_out(rig):
    r = rig(total=5)
    r.sim.instead_of_enemy = "dark"
    real = r.sim.screenshot

    def screenshot():
        r.sim._settle()
        if r.sim.state == "dark":
            if r.sim.state_age > 200:
                r.sim._enter("result")
            return texture(9)
        return real()

    r.sim.screenshot = screenshot
    r.sim.enemy_index = 0
    before = len(r.sim.taps)
    assert r.run() == "unsure"
    assert r.sim.fights == 1 and r.sim.state == "village"
    assert "ranked_scout" in r.saved
    # Attack, the card, "Attack!", and the way home from the result: nothing on the unknown.
    assert [state for state, _ in r.sim.taps[before:]] == [
        "village", "attack_menu", "army_window", "confirm", "result",
    ]  # fmt: skip
    r.clean()


def test_a_view_that_is_not_proven_is_tried_again_and_never_left(rig):
    r = rig(once=True)
    r.sim.drop = ["wheel"] * 2
    assert r.run() == "done" and r.sim.fights == 1 and r.sim.deployed
    r.clean()


def test_a_battle_in_which_nothing_can_be_laid_down_is_waited_out(rig):
    r = rig(total=5)
    r.sim.drop = ["wheel"] * 100
    r.sim.zoom_needed = 50
    assert r.run() == "unsure" and r.sim.fights == 1 and r.sim.deployed == []
    r.clean()


def test_an_attack_button_that_is_ignored_costs_nothing(rig):
    r = rig(once=True)
    r.sim.ignore = ["start"]
    assert r.run() == "done" and r.sim.fights == 1
    assert len(r.status.attacks) == 1
    r = rig(once=True)
    r.sim.ignore = ["start"] * 50
    assert r.run() == "no_battle"
    assert r.sim.fights == 0 and r.sim.state == "village" and r.status.attacks == []
    r.clean()


def test_the_question_before_the_battle_is_answered(rig):
    # Live 26.12.: "Confirm Attack" stood there for ten minutes, unanswered.
    r = rig(once=True)
    r.sim.ignore = ["confirm"] * 2
    assert r.run() == "done" and r.sim.fights == 1 and len(r.status.attacks) == 1
    r.clean()
    r = rig(once=True)
    r.sim.asks = False  # a game that does not ask
    assert r.run() == "done" and r.sim.fights == 1
    r.clean()


def test_a_question_that_ignores_its_answer_is_cancelled(rig):
    r = rig(once=True)
    r.sim.ignore = ["confirm"] * 50
    assert r.run() == "no_battle"
    assert r.sim.fights == 0 and r.sim.state == "village" and r.status.attacks == []
    r.clean()


@pytest.mark.parametrize("after", [2.8, 3.0, 3.1, 3.2, 3.3, 3.5, 4.0])
def test_a_question_that_opens_late_is_answered(rig, clock, monkeypatch, after):
    r = rig(once=True)
    r.sim.asks_after = after
    real = r.sim.screenshot

    def screenshot():
        clock.advance(0.1)
        return real()

    monkeypatch.setattr(r.sim, "screenshot", screenshot)
    assert r.run() == "done" and r.sim.fights == 1 and len(r.status.attacks) == 1
    r.clean()


def test_a_question_that_closes_without_a_battle_costs_nothing(rig):
    r = rig(once=True)
    r.sim.refuses = 1
    assert r.run() == "done" and r.sim.fights == 1 and len(r.status.attacks) == 1
    r.clean()


def test_a_stop_while_the_question_is_open_cancels_it(rig, monkeypatch):
    r = rig()
    real = r.sim.look_confirm

    def look_confirm(frame):
        r.halt = r.halt or real(frame)
        return real(frame)

    for module in ("ranked_search", "ranked_tap"):
        monkeypatch.setattr(f"cocbot.{module}.confirm_shown", look_confirm)
    r.tick()
    assert (r.sim.fights, r.sim.state, r.routine.ended) == (0, "village", "")
    assert r.status.attacks == []
    r.clean()


@pytest.mark.parametrize("error", [KeyboardInterrupt, SessionLocked])
def test_a_cut_while_the_question_is_open_is_no_attack(rig, monkeypatch, error):
    r = rig()
    look, at = r.sim.screenshot, ["confirm"]

    def screenshot():
        frame = look()
        if at and r.sim.state == at[0]:
            at.pop()
            raise error("cut")
        return frame

    monkeypatch.setattr(r.sim, "screenshot", screenshot)
    with pytest.raises(error):
        r.tick()
    assert r.sim.fights == 0 and r.status.attacks == [] and r.routine.ended == ""
    # Nobody taps in a locked session: the question stays, and the game is restarted.
    assert r.sim.state == ("confirm" if error is SessionLocked else "village")
    r.sim._enter("village")
    assert r.run() == "done" and r.sim.fights == 2
    r.clean()


@pytest.mark.parametrize("after", [3.0, 10.0, 40.0])
def test_clouds_that_come_late_after_the_answer_are_not_missed(rig, after):
    r = rig(once=True)
    r.sim.window_after = after
    assert r.run() == "done" and r.sim.fights == 1
    assert len(r.status.attacks) == 1 and r.status.attacks[0].finished
    r.clean()


def test_a_session_locked_at_the_answer_is_no_attack(rig, monkeypatch):
    r = rig()
    tap, at = r.sim.tap, ["confirm"]

    def locked(point):
        if at and r.sim.state == at[0]:
            at.pop()
            raise SessionLocked("locked")
        tap(point)

    monkeypatch.setattr(r.sim, "tap", locked)
    with pytest.raises(SessionLocked):
        r.tick()
    assert r.sim.fights == 0 and r.status.attacks == [] and r.routine.ended == ""


def test_pictures_that_fail_at_the_question_are_waited_for_only_so_long(rig, clock, monkeypatch):
    r = rig(once=True)
    real, seen = r.sim.screenshot, []

    def screenshot():
        if r.sim.state == "confirm":
            seen.append(clock.now)
            if 2 < len(seen) and clock.now - seen[0] < 900:
                raise BotError("no picture")
        return real()

    monkeypatch.setattr(r.sim, "screenshot", screenshot)
    searches = []
    run = RankedSearch.run

    def timed(self, *args, **kwargs):
        try:
            return run(self, *args, **kwargs)
        finally:
            searches.append(clock.now)

    monkeypatch.setattr(RankedSearch, "run", timed)
    r.run()
    assert searches and searches[0] - seen[0] < 400


def test_a_menu_that_does_not_open_is_tried_a_few_times_and_the_window_is_woken(rig):
    class Game:
        woken = 0

        def wake_up(self):
            self.woken += 1
            return True

    r = rig()
    r.game = Game()
    r.sim.ignore = ["attack"] * 100
    assert r.run() == "no_battle"
    assert r.game.woken == TRIES and r.sim.fights == 0


def test_a_dry_run_sends_nothing(rig):
    r = rig()
    r.device = DryRunDevice(r.sim)
    assert r.run() == "no_battle" and r.sim.taps == []


def test_no_button_stands_on_something_that_costs():
    buttons = ranked_buttons(shipped_scout_layout())
    assert set(buttons) == {
        "attack", "ranked_match", "ranked_start", "ranked_confirm", "ranked_cancel",
        "close_window", "close_menu",
    }  # fmt: skip
    for button in buttons.values():
        assert not any(contains(region, button.tap) for region in FORBIDDEN.values())
    assert any(contains(region, Point(960, 563)) for region in FORBIDDEN.values()), "medals"
    assert not contains(RECTS["find_match"], buttons["ranked_match"].tap)
    assert "end_battle" in BUDGETS  # the name the battle must not use when it counts


def test_the_file_of_the_window(tmp_path, rig):
    r = rig(once=True)
    r.run()
    path = tmp_path / FILE
    good = json.loads(path.read_text(encoding="utf-8"))
    assert set(good) == {
        "version", "run_id", "at", "used", "total", "attacks", "end", "reason",
    }  # fmt: skip
    assert r.status.stars == r.status.attacks[0].stars
    bad = [{"end": "else"}, {"used": "1"}, {"attacks": [{"at": 1, "stars": -1}]}, {"x": 1},
           {"version": 2}, {"attacks": 3}, {"at": float("nan")},
           {"attacks": [{"at": 1, "finished": 1}]}]  # fmt: skip
    for change in bad:
        path.write_text(json.dumps(good | change), encoding="utf-8")
        assert read_status(tmp_path) is None, change
    path.unlink()
    assert read_status(tmp_path) is None


def test_a_file_that_cannot_be_written_stops_no_battle(rig, monkeypatch):
    def refuse(*_args):
        raise OSError("full")

    monkeypatch.setattr("cocbot.ranked_status.write_json", refuse)
    assert rig(once=True).run() == "done"


def test_a_device_that_fails_on_the_way_in_is_no_attack(rig):
    r = rig(once=True)
    r.sim.fail_screenshot_at = 4
    assert r.run() == "done" and r.sim.fights == 1
