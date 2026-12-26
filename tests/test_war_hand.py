import pytest
from frames import shipped_classifier
from war_game import WarGame, map_frame, village

from cocbot import war_hand
from cocbot.config import load_config
from cocbot.errors import AdbError, SessionLocked
from cocbot.geometry import Point
from cocbot.night_hand import near
from cocbot.war_hand import WarStatus, make_war_hand
from cocbot.war_look import WarPhase, to_enemy, war_button, war_details
from cocbot.war_tap import KINDS, WarError, WarTapper, check_point

# Where a tap does harm on a war screen or in the village (the middle of each button).
NEVER = {
    "Start War!": Point(1005, 660),
    "Start War! (its middle)": Point(807, 662),
    "clan chat": Point(60, 375),
    "War Results": Point(600, 150),
    "War Details": Point(1128, 683),
    "war information": Point(1159, 37),
    "Scout": Point(604, 625),
    "gems": Point(1025, 163),
    "shop": Point(1141, 400),
    "a base": Point(440, 280),
    "Build": Point(1128, 680),
}
# "Build" and the shop are in the village, where these buttons are not found.
OWN = {
    ("shop", "to_enemy"), ("shop", "to_own"), ("a base", "base_1"),
    ("War Details", "war_details"), ("Build", "war_details"),
}  # fmt: skip


def visit(game, *, dry_run=False):
    saved = []
    hand = make_war_hand(
        load_config(),
        shipped_classifier(),
        game,
        dry_run=dry_run,
        save=lambda _frame, label: saved.append(label),
        sleep=game.clock.sleep,
        clock=game.clock,
    )
    return hand.run(), saved


def test_the_way_through_an_ended_war():
    game = WarGame()
    result, saved = visit(game)
    assert (result.status, result.results, game.place) == (WarStatus.DONE, True, "village")
    assert result.taps == ("war_button", "view_map", "to_enemy", "return_home")
    assert result.own.phase is result.enemy.phase is WarPhase.ENDED
    assert [base.stars for base in result.enemy.bases] == [3, 3, 2, 3, 3]
    assert saved == []


def test_the_way_through_a_preparation_day():
    game = WarGame(header="preparation")
    result, _ = visit(game)
    assert (result.status, result.results, game.place) == (WarStatus.DONE, False, "village")
    assert result.taps == ("war_button", "to_enemy", "return_home")
    assert result.enemy.spectator is True


def test_an_unknown_header_is_kept_as_a_picture():
    game = WarGame(header="strange")
    result, saved = visit(game)
    assert result.status is WarStatus.DONE and game.place == "village"
    assert result.enemy.phase is WarPhase.UNKNOWN and saved == ["war_phase", "war_phase"]


@pytest.mark.parametrize(
    ("place", "taps"),
    [
        ("details", ("details_x", "to_enemy", "return_home")),
        ("enemy", ("to_own", "return_home")),
        ("own", ("to_enemy", "return_home")),
    ],
)
def test_it_may_begin_on_a_war_screen(place, taps):
    game = WarGame(place=place)
    result, _ = visit(game)
    assert (result.status, result.taps, game.place) == (WarStatus.DONE, taps, "village")


def test_a_swallowed_tap_is_repeated():
    game = WarGame(deaf=1)
    result, _ = visit(game)
    assert result.status is WarStatus.DONE
    assert result.taps[:3] == ("war_button", "war_button", "view_map")


def test_dry_run_sends_nothing():
    game = WarGame()
    result, _ = visit(game, dry_run=True)
    assert (result.status, game.taps, game.place) == (WarStatus.DRY, [], "village")
    assert result.taps == ("war_button",)
    game = WarGame(place="own")
    assert visit(game, dry_run=True)[0].status is WarStatus.DRY and game.taps == []


def test_no_button_and_no_village_get_no_tap():
    game = WarGame(button=False)
    assert visit(game)[0].status is WarStatus.NO_BUTTON and game.taps == []
    # Its "Return Home" is not pressed: this visit did not open that screen.
    game = WarGame(place="strange")
    assert visit(game)[0].status is WarStatus.UNREADABLE and game.taps == []
    game = WarGame(place="popup")
    assert visit(game)[0].status is WarStatus.SKIPPED and game.taps == []


def test_an_unknown_war_screen_is_left_with_return_home():
    game = WarGame(fault="strange")
    result, saved = visit(game)
    assert (result.status, game.place) == (WarStatus.UNREADABLE, "village")
    assert result.taps == ("war_button", "return_home") and saved == ["war_unexpected"]


def test_an_arrow_that_does_nothing_ends_at_home():
    game = WarGame(fault="no_arrow")
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.UNREADABLE, "village")
    assert result.taps.count("to_enemy") == KINDS["to_enemy"].budget and result.enemy is None


def test_a_popup_on_the_way_is_not_tapped():
    game = WarGame(fault="popup")
    result, saved = visit(game)
    # Not at home is never the harmless "skipped".
    assert (result.status, game.place, saved) == (WarStatus.STUCK, "popup", [])
    assert result.taps[-1] == "to_enemy" and "popup" in result.reason


def test_a_popup_that_goes_away_is_only_skipped():
    game = WarGame(fault="popup", popup_s=25)
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.SKIPPED, "village")


def test_no_way_home_is_stuck_and_ends():
    game = WarGame(fault="no_home")
    result, saved = visit(game)
    assert result.status is WarStatus.STUCK and "war_stuck" in saved
    assert result.taps.count("return_home") == KINDS["return_home"].budget


def test_a_refused_tap_still_goes_home(monkeypatch):
    game = WarGame()
    monkeypatch.setattr(war_hand, "to_enemy", lambda frame: Point(807, 662))
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.LOST, "village")
    assert not any(near(tap, Point(807, 662), 100) for tap in game.taps)


def test_an_error_of_the_device_goes_home_and_up(monkeypatch):
    game = WarGame()
    broken = iter([True])
    real = war_hand.war_look

    def look(frame):
        if game.place == "own" and next(broken, False):
            raise AdbError("one bad frame")
        return real(frame)

    monkeypatch.setattr(war_hand, "war_look", look)
    with pytest.raises(AdbError):
        visit(game)
    assert game.place == "village"


def failing_way_home(monkeypatch, times):
    """The first looks at "Return Home" end in an error of the device."""
    left = iter(range(times))
    real = war_hand.return_home

    def look(frame):
        if next(left, None) is not None:
            raise AdbError("a bad frame on the way home")
        return real(frame)

    monkeypatch.setattr(war_hand, "return_home", look)


def test_the_way_home_is_tried_again_after_an_error(monkeypatch):
    game = WarGame()
    failing_way_home(monkeypatch, 2)
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.DONE, "village")


def test_an_error_that_stays_is_logged_as_stuck_and_raised(monkeypatch, caplog):
    game = WarGame()
    failing_way_home(monkeypatch, 1000)
    with caplog.at_level("INFO"), pytest.raises(AdbError, match="on the way home"):
        visit(game)
    assert caplog.text.count("war_home_error") == war_hand.HOME_TRIES
    assert "status=stuck" in caplog.text and game.place == "enemy"


def test_a_frozen_game_gets_no_second_return_home():
    """It would be handled in the village, where "Battle" stands at that place."""
    game = WarGame(freeze_s=20)
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.DONE, "village")
    assert result.taps.count("return_home") == 1


def test_a_village_that_does_not_stay_is_not_home():
    """Two taps wait in a game frozen even longer: the second one opens the battle menu."""
    game = WarGame()
    hand = make_war_hand(
        load_config(), shipped_classifier(), game, dry_run=False, save=lambda *_: None,
        sleep=game.clock.sleep, clock=game.clock,
    )  # fmt: skip
    hand.arrived = True
    hand.tapper.sent += ["return_home"] * 2
    game.waiting = [(5.0, Point(74, 684))]
    assert hand._way_home() != "" and game.place == "battle"


@pytest.mark.parametrize("delays", [(999, 15), (25, 999)])
def test_a_war_button_that_answers_late_does_not_leave_the_war_open(delays):
    game = WarGame(delays=delays)
    result, _ = visit(game)
    assert (result.status, game.place) == (WarStatus.UNREADABLE, "village")
    assert result.taps == ("war_button", "war_button", "return_home")


def test_words_that_still_fade_in_are_waited_for():
    game = WarGame()
    hand = make_war_hand(
        load_config(), shipped_classifier(), game, dry_run=False, save=lambda *_: None,
        sleep=game.clock.sleep, clock=game.clock,
    )  # fmt: skip
    looks = iter(["no_spectator"] * 4)
    game.screenshot = lambda: map_frame(True, next(looks, "preparation"))
    assert hand.read()[1].spectator is True
    # Words that never come are not waited for without end.
    game.screenshot = lambda: map_frame(True, "no_spectator")
    assert hand.read()[1].spectator is None


def test_a_locked_session_gets_no_more_input(monkeypatch):
    game = WarGame()
    monkeypatch.setattr(
        war_hand, "view_map", lambda frame: (_ for _ in ()).throw(SessionLocked("locked"))
    )
    with pytest.raises(SessionLocked):
        visit(game)
    assert len(game.taps) == 1


def test_the_button_counts_only_on_a_frame_of_the_plain_village():
    """A window may come up between the first look and the tap."""
    game = WarGame()
    hand = make_war_hand(
        load_config(), shipped_classifier(), game, dry_run=False, save=lambda *_: None,
        sleep=game.clock.sleep, clock=game.clock,
    )  # fmt: skip
    assert hand.village_button(village()) == Point(58, 461)
    hand.home_problem = lambda frame: "a window is open"
    assert hand.village_button(village()) is None


def test_a_point_seen_only_once_is_not_tapped():
    game = WarGame()
    hand = make_war_hand(
        load_config(), shipped_classifier(), game, dry_run=False, save=lambda *_: None,
        sleep=game.clock.sleep, clock=game.clock,
    )  # fmt: skip
    seen = iter([Point(58, 461)])
    assert not hand.press("war_button", lambda frame: next(seen, None))
    jumping = iter(range(41, 80, 5))
    assert not hand.press("war_button", lambda frame: Point(next(jumping, 41), 461))
    assert game.taps == []


# --- the tapper ----------------------------------------------------------------------------
def test_there_is_no_other_kind_of_tap():
    assert set(KINDS) == {
        "war_button", "view_map", "to_enemy", "to_own", "return_home", "details_x",
        "war_details", "enemy_team", "defenses", "base_1", "base_2", "base_3",
        "panel_left", "panel_right",
    }  # fmt: skip
    assert check_point("war_button", war_button(village())) is None
    assert check_point("to_enemy", to_enemy(map_frame(False))) is None


@pytest.mark.parametrize("name", NEVER)
def test_what_is_never_tapped(name):
    game = WarGame()
    tapper = WarTapper(game, game.clock.sleep)
    for kind in KINDS:
        if (name, kind) in OWN:
            continue  # the button of this kind stands there, on another screen or this one
        with pytest.raises(WarError):
            tapper.tap(kind, NEVER[name])
    with pytest.raises(WarError):
        tapper.tap("start_war", NEVER[name])
    assert game.taps == [] and tapper.sent == []


def test_the_whole_panel_of_a_base_is_forbidden():
    """Its arrows, the panel and "Scout", which reaches from x 543 to 665 and y 610 to 643."""
    for x in range(298, 904, 11):
        for y in (*range(530, 640, 10), 643):
            with pytest.raises(WarError, match="base panel|Start War!"):
                check_point("view_map", Point(x, y))


def test_the_whole_start_war_button_is_forbidden():
    for x in range(704, 912, 8):
        for y in range(631, 694, 8):
            for kind in KINDS:
                with pytest.raises(WarError, match="Start War!"):
                    check_point(kind, Point(x, y))


def test_the_arrows_are_not_found_in_the_village():
    """The shop stands at the place of the arrows, "Battle" at that of "Return Home"."""
    assert to_enemy(village()) is None and war_details(village()) is None
    assert war_hand.to_own(village()) is None and war_hand.return_home(village()) is None


def test_the_budget_is_kept():
    game = WarGame(deaf=99)
    tapper = WarTapper(game, game.clock.sleep)
    for _ in range(KINDS["war_button"].budget):
        tapper.tap("war_button", Point(58, 461))
    with pytest.raises(WarError, match="budget"):
        tapper.tap("war_button", Point(58, 461))
