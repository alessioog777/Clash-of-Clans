"""How long the hero's ability is held back, and the line each battle leaves behind."""

import json
import logging

import numpy as np
import pytest
from night_battle_game import BattleGame, fight
from night_game import make_hand

from cocbot.geometry import Point
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO, CardState, read_cards
from cocbot.night_config import NightConfig
from cocbot.night_record import BattleRecord
from cocbot.night_result import NightEnd
from cocbot.night_state import BATTLES_NAME, NightLog
from cocbot.night_vision import battle_phase
from cocbot.state import Screen

P, U, D, R, X = (
    CardState.PLACED,
    CardState.USED,
    CardState.DEAD,
    CardState.READY,
    CardState.UNKNOWN,
)
# No speed button, never won: the first stage goes on for its 120 s.
LONG = {"speed_from": 999.0, "wins_after": (0.0, 0.0)}


def play(game: BattleGame, folder=None, **config):
    memory = NightLog(folder / "night.json" if folder else None)
    cfg = NightConfig(enabled=True, dry_run=False, **config)
    outcome = NightBattle(make_hand(game, cfg, memory=memory)).fight()
    lines = (folder / BATTLES_NAME).read_text("utf-8").splitlines() if folder else []
    return outcome, [json.loads(line) for line in lines]


def hero(game: BattleGame, kind: str = "ability") -> list[float]:
    """Seconds after his first placing."""
    first = next(at for at, name, what in game.log if name == "ground" and what[0] == HERO)
    return [at - first for at, name, what in game.log if (name, what) == (kind, HERO)]


# -- the wait -------------------------------------------------------------------------
def test_without_a_hold_the_ability_is_used_whenever_it_is_loaded():
    game = BattleGame(**LONG)
    play(game)
    used = hero(game)
    assert used[0] < 16 and len(used) >= 7
    assert all(13 <= b - a < 15 for a, b in zip(used, used[1:], strict=False))


def test_a_hold_counts_from_the_placing_and_from_every_load():
    game = BattleGame(**LONG)
    play(game, hero_hold_s=40)
    used = hero(game)
    assert len(used) == 2
    assert 40 <= used[0] < 42 and 40 <= used[1] - used[0] < 42


def test_a_load_the_game_started_itself_starts_the_wait_again(tmp_path):
    game = BattleGame(hero_low=(30.0,), **LONG)
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    (itself,), used = hero(game, "itself"), hero(game)
    assert 30 <= itself < 32 and 40 <= used[0] - itself < 42
    assert [load["tapped"] for load in line["hero_loads"]] == [False, True, True]


def test_a_new_stage_starts_the_wait_again():
    game = BattleGame(speed_from=999.0, wins_after=(50.0, 60.0))
    outcome, _ = play(game, hero_hold_s=40)
    assert outcome.stages == 2
    placed = [at for at, kind, what in game.log if kind == "ground" and what[0] == HERO]
    used = [at for at, kind, what in game.log if (kind, what) == ("ability", HERO)]
    assert len(used) == 2
    assert all(40 <= tap - down < 42 for tap, down in zip(used, placed, strict=True))


def test_a_troop_that_is_tried_again_does_not_start_the_heros_wait_again():
    game = BattleGame(refuses=lambda stage, slot, _: slot == 5, **LONG)
    play(game, hero_hold_s=40)
    assert 40 <= hero(game)[0] < 58  # one round of refused tries may lie before it


def test_the_wait_runs_four_times_as_fast_at_4x():
    """By the clock the ability would be kept until the last minute is over in 15 s."""
    game = BattleGame(speed_from=20.0, wins_after=(0.0, 0.0))
    play(game, hero_hold_s=40)
    speed = next(at for at, kind, _ in game.log if kind == "speed")
    first = next(at for at, kind, what in game.log if (kind, what) == ("ability", HERO))
    down = first - hero(game)[0]
    assert 40 <= speed - down + 4 * (first - speed) < 48


def test_a_button_that_cannot_be_read_at_first_still_counts_as_4x(tmp_path):
    game = BattleGame(speed_from=20.0, wins_after=(0.0, 0.0))
    inner = game.screenshot

    def shot():
        frame = inner()
        if game.fast_at is not None and game.clock() - game.fast_at < 4:
            frame[445:519, 1120:1190] = 0
        return frame

    game.screenshot = shot
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    speed = game.fast_at
    used = [at for at, kind, what in game.log if (kind, what) == ("ability", HERO)]
    assert game.kinds("speed") == [1] and set(line["speed_s"]) == {"1"}
    assert len(used) >= 4 and used[0] > speed
    assert all(10 <= b - a < 14 for a, b in zip(used, used[1:], strict=False))


def test_a_speed_tap_that_got_lost_does_not_count_as_4x(tmp_path):
    game = BattleGame(speed_from=20.0, wins_after=(0.0, 0.0))
    inner = game.tap

    def tap(point):
        inner(point)
        game.look, game.fast_at = "1x", None

    game.tap = tap
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    assert game.kinds("speed") == [1, 1] and line["speed_s"] == {}
    assert 40 <= hero(game)[0] < 42


def test_an_ability_the_game_fired_during_the_placing_is_a_load(tmp_path):
    game = BattleGame(refuses=lambda stage, slot, _: slot == 5, hero_low=(4.5,), **LONG)
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    (itself,), used = hero(game, "itself"), hero(game)
    assert 40 <= used[0] - itself < 60  # one round of refused tries may lie before it
    assert [load["tapped"] for load in line["hero_loads"]][:2] == [False, True]


def test_a_fall_during_the_placing_does_not_hide_the_load_before_it(tmp_path):
    game = BattleGame(refuses=lambda stage, slot, _: slot == 5, hero_low=(3.0, 5.0), **LONG)
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    assert [load["tapped"] for load in line["hero_loads"]] == [False]
    assert line["dead_s"]["hero"] < 7 and line["hero_ready_to_dead"] is None


# -- what is remembered ---------------------------------------------------------------
def watched(*looks: tuple[float, CardState], hold: float = 0.0) -> BattleRecord:
    record = BattleRecord(hold)
    record.placed(HERO, Point(1, 1), 0.0)
    for at, state in looks:
        see(record, state, at)
    return record


def see(record: BattleRecord, state: CardState, at: float) -> None:
    record.look({HERO: state, 1: P}, at)


def test_the_white_card_right_after_the_placing_is_no_load():
    record = watched((1.0, U), (2.0, P), (12.0, P))
    assert record.loads == [] and record.hero_since == 0.0


def test_a_white_card_that_stays_is_a_load():
    record = watched((1.0, U), (4.0, U), (5.0, U))
    assert record.loads == [(1, 4.0, False)] and record.hero_since == 4.0


def test_a_refused_tap_does_not_make_the_next_load_one_of_the_bot():
    """Live 24.12., battle 4: tapped at 30.0 s a moment too early, the game fired at 32.1 s."""
    record = watched((17.0, P), (18.0, U), (30.0, P))
    record.hero_tapped = True
    see(record, P, 31.1)
    see(record, U, 32.1)
    assert record.loads == [(1, 18.0, False), (1, 32.1, False)]


def test_an_unsure_look_changes_nothing():
    record = watched((17.0, P))
    record.hero_tapped = True
    see(record, X, 18.0)
    see(record, U, 19.0)
    assert record.loads == [(1, 19.0, True)]


def test_ready_straight_to_dead_is_told_from_a_fall_while_loading():
    assert watched((10.0, P), (11.0, U), (12.0, D)).line()["hero_ready_to_dead"] is None
    record = watched((10.0, P), (15.0, P), (16.0, D), (17.0, D))
    assert record.line()["hero_ready_to_dead"] == {
        "s": 16.0, "ready_s": 5.0, "gap_s": 1.0, "sure": True,
    }  # fmt: skip
    see(record, R, 18.0)  # in the hand again: he never fell
    line = record.line()
    assert (line["hero_ready_to_dead"], line["dead_s"]) == (None, {})


def test_a_fall_right_after_the_bots_tap_is_a_use():
    record = watched((10.0, P), (41.0, P))
    record.hero_tapped = True
    see(record, D, 42.0)
    assert record.line()["hero_ready_to_dead"] is None and record.loads == [(1, 42.0, True)]


@pytest.mark.parametrize(
    ("looks", "fast"),
    [
        (((17.0, P), (18.0, U), (30.0, P), (31.0, P), (32.0, D)), None),  # looks ready too early
        (((10.0, P), (15.0, P), (18.0, D)), None),  # the game may have fired it in between
        (((10.0, P), (15.0, P), (15.6, D)), 12.0),  # 2.4 s of the game at "4x"
    ],
)
def test_a_fall_that_proves_nothing_is_not_sure(looks, fast):
    record = watched(*looks)
    if fast is not None:
        record.fast[1] = fast
    assert record.line()["hero_ready_to_dead"]["sure"] is False


def test_the_fade_before_the_result_is_no_fall_of_the_hero(tmp_path):
    """Live 24.12.: "Battle ends in" was still read, the bar was black already."""
    game = BattleGame(speed_from=999.0, wins_after=(30.0, 30.0))
    inner, faded = game.screenshot, []

    def shot():
        frame = inner()
        if game.place != "result" or faded:
            return frame
        faded.append(dict(game.cards))
        frame = fight("second_a.jpg").copy()
        frame[5:62, 520:680] = fight("ends_in.png")
        frame[606:] = 0
        assert read_cards(frame)[HERO] is D and battle_phase(frame) is Screen.NIGHT_BATTLE
        return frame

    game.screenshot = shot
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    assert faded[0][HERO] == "field" and line["stars"] == 6
    assert line["hero_ready_to_dead"] is None and "hero" not in line["dead_s"]


def test_two_waits_take_turns(tmp_path):
    for _ in range(4):
        game = BattleGame(**LONG)
        config = {"hero_hold_s": 28, "hero_hold_usual_s": 40, "hero_hold_every": 2}
        _, lines = play(game, tmp_path, **config)
        assert 0 <= hero(game)[0] - lines[-1]["hero_hold_s"] < 6
    assert [line["hero_hold_s"] for line in lines] == [40, 28, 40, 28]


def test_a_search_without_an_opponent_takes_no_turn(tmp_path, monkeypatch):
    config = {"hero_hold_s": 28, "hero_hold_usual_s": 40, "hero_hold_every": 2}
    for _ in range(2):
        with monkeypatch.context() as patch:
            patch.setattr("cocbot.night_battle.find_base", lambda hand: False)
            cfg = NightConfig(enabled=True, dry_run=False, **config)
            hand = make_hand(BattleGame(), cfg, memory=NightLog(tmp_path / "night.json"))
            assert NightBattle(hand).fight() is None
        _, lines = play(BattleGame(speed_from=30.0), tmp_path, **config)
    assert [line["hero_hold_s"] for line in lines] == [40, 28]


def test_one_wait_for_all_battles_is_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(NightLog, "hold_turn", lambda *_args: pytest.fail("counted"))
    _, (line,) = play(BattleGame(speed_from=30.0), tmp_path, hero_hold_s=28)
    assert line["hero_hold_s"] == 28


def test_a_battle_that_could_not_be_counted_has_the_usual_wait(tmp_path, monkeypatch):
    def refuse(*_args):
        raise OSError("no space")

    monkeypatch.setattr(NightLog, "hold_turn", refuse)
    config = {"hero_hold_s": 28, "hero_hold_usual_s": 40, "hero_hold_every": 2}
    _, (line,) = play(BattleGame(speed_from=30.0), tmp_path, **config)
    assert line["hero_hold_s"] == 40


# -- the file -------------------------------------------------------------------------
def test_a_battle_leaves_one_line(tmp_path):
    game = BattleGame(speed_from=30.0)
    _, lines = play(game, tmp_path, hero_hold_s=20)
    _, lines = play(BattleGame(speed_from=30.0), tmp_path)
    assert [line["hero_hold_s"] for line in lines] == [20, 0]
    line = lines[0]
    assert set(line) == {
        "time", "hero_hold_s", "drop_places", "dead_s", "hero_loads", "hero_ready_to_dead",
        "speed_s", "stage1_clear_s", "stage1_lives", "ability_by_life", "abilities", "stars",
        "army", "army_plan", "army_failed", "witches_wait_s", "witches_gap_s",
        "stage1_dead_s", "second_hero", "drops",
    }  # fmt: skip
    places = {1: set(), 2: set()}
    for index, (_, point) in enumerate(game.kinds("ground")):
        places[1 if index < 6 else 2].add(point)
    assert line["drop_places"] == {str(stage): len(at) for stage, at in places.items()}
    # Every tap that placed a troop, in its order and with its place and time.
    down = [(slot, (at.x, at.y)) for slot, at in game.kinds("ground")]
    assert [(drop["slot"], (drop["x"], drop["y"])) for drop in line["drops"]] == down
    assert [drop["stage"] for drop in line["drops"]] == [1] * 6 + [2] * (len(down) - 6)
    times = [drop["s"] for drop in line["drops"]]
    assert times[0] == 0 and times == sorted(times)
    assert (line["stars"], line["hero_ready_to_dead"]) == (6, None)
    assert 40 < line["stage1_clear_s"] < 60 and set(line["speed_s"]) == {"1", "2"}
    # Squad 2 fell between the stages.
    assert set(line["dead_s"]) == {"2"} and line["dead_s"]["2"] > line["stage1_clear_s"]
    assert all(load["tapped"] for load in line["hero_loads"])
    assert {load["stage"] for load in line["hero_loads"]} == {1, 2}
    assert line["ability_by_life"] is False and {a["stage"] for a in line["abilities"]} == {1, 2}
    assert {a["slot"] for a in line["abilities"]} <= set(range(1, 9))


def test_a_place_found_on_the_picture_can_be_written():
    record = BattleRecord()
    record.placed(1, Point(np.int64(200), np.int32(480)), 0.0)
    (drop,) = json.loads(json.dumps(record.line()))["drops"]
    assert drop == {"stage": 1, "slot": 1, "x": 200, "y": 480, "s": 0.0}


def test_the_lives_at_the_end_of_the_first_base():
    record = BattleRecord(by_life=True)
    record.placed(1, Point(200, 480), 0.0)
    for slot, life in ((1, 0.8), (2, 0.4), (3, None), (1, 0.61)):
        record.life(slot, life)
    record.look({slot: D if slot == 2 else P for slot in range(9)}, 20.0)
    assert record.line()["stage1_lives"] is None
    record.next_stage(30.0)
    record.life(1, 0.1)
    assert record.line()["stage1_lives"] == {"1": 0.61} and record.line()["ability_by_life"]


def test_the_deaths_of_the_first_base_are_kept_when_the_hero_comes_back():
    record = BattleRecord()
    record.placed(HERO, Point(200, 480), 0.0)
    record.look({slot: D if slot in (HERO, 3) else P for slot in range(9)}, 44.0)
    assert record.line()["stage1_dead_s"] == {"hero": 44.0, "3": 44.0}
    record.next_stage(60.0)
    record.look({slot: D if slot in (2, 3) else P for slot in range(9)}, 70.0)
    line = record.line()
    assert line["dead_s"] == {"2": 70.0, "3": 44.0}
    assert line["stage1_dead_s"] == {"hero": 44.0, "3": 44.0}


def test_a_lost_battle_says_when_the_hero_fell_with_a_ready_ability(tmp_path):
    game = BattleGame(hero_low=(35.0,), saves=False, **LONG)
    _, (line,) = play(game, tmp_path, hero_hold_s=40)
    assert 34 < line["dead_s"]["hero"] < 37 and line["stage1_clear_s"] is None
    assert line["hero_ready_to_dead"]["s"] == line["dead_s"]["hero"]
    assert line["hero_ready_to_dead"]["sure"] is True
    assert line["hero_loads"] == [] and line["stars"] is not None


def test_a_battle_that_was_cut_off_is_written_without_stars(tmp_path):
    game = BattleGame()
    inner = game.screenshot

    def shot():
        if game.kinds("ability"):
            game.place = "village"
        return inner()

    game.screenshot = shot
    with pytest.raises(NightEnd):
        play(game, tmp_path)
    (line,) = (tmp_path / BATTLES_NAME).read_text("utf-8").splitlines()
    assert json.loads(line)["stars"] is None


def test_a_line_that_cannot_be_written_changes_nothing_and_is_logged_once(tmp_path, caplog):
    (tmp_path / BATTLES_NAME).mkdir()
    memory = NightLog(tmp_path / "night.json")
    cfg = NightConfig(enabled=True, dry_run=False)
    with caplog.at_level(logging.WARNING, logger="cocbot.night"):
        assert NightBattle(make_hand(BattleGame(), cfg, memory=memory)).fight().stars == 6
        memory.battle_record({"stars": 1})
    assert caplog.text.count("night_record_failed") == 1
