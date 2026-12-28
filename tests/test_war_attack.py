"""``cocbot war --target ID --attack`` against a drawn Battle Day (``war_attack_game``)."""

import json
from pathlib import Path

import frames
import pytest
from attack_rig import quick_classifier
from test_panel_clan import Rig
from test_war_jobs import Desk
from war_attack_game import BATTLE, WarAttackGame
from war_team_frames import panel_frame

import cocbot
from cocbot import war_attack, war_cli
from cocbot.control_files import ControlAction, new_id, write_json
from cocbot.errors import ConfigError, InputError
from cocbot.geometry import Point, Region
from cocbot.war_attack_file import NoteError, begin_note, note_path, read_note
from cocbot.war_attack_look import attack_button
from cocbot.war_config import WarAttack, WarConfig, parse_war, war_config
from cocbot.war_files import (
    ListPhase,
    TargetCode,
    TargetResult,
    WarBase,
    WarList,
    WarPick,
    read_list,
    read_pick,
    write_list,
    write_result,
)

ON, DRY = WarAttack.ON, WarAttack.DRY


class AttackDesk(Desk):
    def __init__(self, directory: Path, monkeypatch) -> None:
        super().__init__(directory, monkeypatch)
        self.monkeypatch = monkeypatch
        self.mode = ON
        monkeypatch.setattr(war_cli, "war_config", lambda _path: WarConfig(self.mode))
        monkeypatch.setattr("test_war_jobs.shipped_classifier", quick_classifier)
        self.id = ""

    def attack(self, game: WarAttackGame, number: int = 6) -> TargetCode:
        """The list of before, a fresh pick, and the job the panel starts for it."""
        self.seed(header=BATTLE)
        # The troop bar is modelled (``AttackSim.read_bar``), everything else is read.
        self.monkeypatch.setattr(
            "cocbot.attack.read_troop_bar", lambda frame, _layout: game.battle.read_bar(frame)
        )
        self.id = self.pick(number)
        self.exit = self.run(game, "--target", self.id, "--attack")
        self.result = read_list(self.directory).result
        assert self.result.pick_id == self.id and self.result.number == number
        assert game.battle.bad == []
        assert not {"end_battle", "next"} & set(game.battle.pressed)
        return self.result.code

    @property
    def note(self):
        return read_note(self.directory, self.id)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return AttackDesk(tmp_path, monkeypatch)


# -- the whole way ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("way", "back"),
    [((), "enemy"), (("window",), "village"), (("window", "confirm"), "enemy"),
     (("confirm",), "enemy"), (("confirm", "window"), "own")],
)  # fmt: skip
def test_the_picked_base_is_attacked_once_and_the_result_recorded(desk, way, back):
    game = WarAttackGame(way=way, back=back)
    assert desk.attack(game) is TargetCode.ATTACKED and desk.exit == 0
    assert (game.struck, game.panel, game.place) == (1, 0, "village")
    assert len(game.battle.deployed) > 20 and "go_home" in game.battle.pressed
    note = desk.note
    assert (note.number, note.begun, note.finished) == (6, True, True)
    assert note.stars is not None and (note.stars, note.percent) == (
        desk.result.stars, desk.result.percent,
    )  # fmt: skip
    assert {"war_panel", "war_battle_result"} <= set(desk.saved)


def test_the_first_troop_is_down_fast(desk):
    game = WarAttackGame()
    seen: list[float] = []
    real = game.battle._map_tap

    def tapped(point: Point) -> None:
        real(point)
        if game.battle.deployed and not seen:
            seen.append(game.clock.now)

    game.battle._map_tap = tapped
    begun: list[float] = []
    game.battle.begin = lambda: (begun.append(game.clock.now), type(game.battle).begin(game.battle))
    assert desk.attack(game) is TargetCode.ATTACKED
    assert seen[0] - begun[0] < 25


def test_an_ignored_tap_is_sent_again_and_noted_once(desk):
    game = WarAttackGame(ignored=1)
    assert desk.attack(game) is TargetCode.ATTACKED
    assert game.struck == 2 and len(list(desk.directory.glob("war_attack.*.json"))) == 1


def test_a_button_that_does_nothing_is_left(desk):
    game = WarAttackGame(ignored=99)
    assert desk.attack(game) is TargetCode.NOT_ATTACKED and desk.exit == 1
    assert game.struck == 2 and game.place == "village" and not game.fought
    assert desk.note.begun is False and desk.note.finished is False


# -- what forbids the attack -----------------------------------------------------------------
def test_an_army_that_is_not_full_ends_it_in_the_village(desk):
    game = WarAttackGame(army_full=False)
    assert desk.attack(game) is TargetCode.ARMY_NOT_FULL
    assert (game.struck, game.place) == (0, "village") and desk.note is None
    assert "war_panel" not in desk.saved


def test_an_army_that_is_not_full_in_the_window_closes_it(desk):
    game = WarAttackGame(way=("window",), window_full=False)
    assert desk.attack(game) is TargetCode.ARMY_NOT_FULL
    assert (game.struck, game.place, game.fought) == (1, "village", False)
    assert desk.note.begun is False and "war_battle_army" in desk.saved


@pytest.mark.parametrize("game", [
    {"button_look": "grey"}, {"button_look": "none"}, {"header": "preparation"},
    {"header": "no_spectator"}, {"header": "battle"}, {"header": "ended"},
])  # fmt: skip
def test_no_lit_button_or_no_battle_day_is_no_attack(desk, game):
    game = WarAttackGame(**game)
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.struck, game.place) == (0, "village") and desk.note is None
    assert "war_attack_button" in desk.saved


def test_a_name_that_is_not_sure_is_not_attacked(desk):
    game = WarAttackGame(titles={6: "Somebody"})
    assert desk.attack(game) is TargetCode.NAME_UNSURE
    assert (game.struck, game.place) == (0, "village") and desk.note is None


def test_another_war_is_not_attacked(desk):
    game = WarAttackGame(clans=("ALPHA", "SIGMA"))
    assert desk.attack(game) is TargetCode.OTHER_WAR and game.struck == 0


def test_a_visit_that_begins_on_the_map_knows_no_army(desk):
    game = WarAttackGame(place="own")
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.struck, game.place) == (0, "village")


# -- what nobody has seen --------------------------------------------------------------------
def test_an_unknown_screen_behind_the_button_is_saved_and_never_tapped(desk):
    game = WarAttackGame(leads="nowhere")
    # Fewer looks: the waiting is long.
    game.clock.sleep = lambda seconds: game.clock.advance(seconds * 8)
    assert desk.attack(game) is TargetCode.ATTACK_UNSURE and desk.exit == 1
    assert (game.struck, game.place) == (1, "nowhere")
    assert "war_battle_scout" in desk.saved
    assert desk.note.begun is True and desk.note.finished is False
    assert game.clock.now < 1800  # it does not wait for ever


def test_the_bare_map_behind_the_button_is_no_battle(desk):
    game = WarAttackGame(leads="own")
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.struck, game.place) == (1, "village") and desk.note.begun is False


# -- once per pick ----------------------------------------------------------------------------
def test_a_used_pick_is_never_attacked_again(desk):
    assert desk.attack(WarAttackGame()) is TargetCode.ATTACKED
    game = WarAttackGame()
    assert desk.run(game, "--target", desk.id, "--attack") == 1
    assert game.taps == [] and read_list(desk.directory).result.code is TargetCode.ATTACKED


def test_the_note_is_on_the_disk_before_the_tap(desk):
    game = WarAttackGame()
    real, there = game._attack_way, []

    def way(point):
        if game.place == "enemy" and game.panel and 606 <= point.x < 740 and point.y < 640:
            there.append(note_path(desk.directory, desk.id).exists())
        return real(point)

    game._attack_way = way
    desk.attack(game)
    assert there == [True]


def test_without_a_note_there_is_no_attack(desk, monkeypatch):
    def fails(directory, pick, now):
        note_path(directory, pick.id).write_text("{}", encoding="utf-8")
        return begin_note(directory, pick, now)

    monkeypatch.setattr(war_attack, "begin_note", fails)
    game = WarAttackGame()
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.struck, game.place) == (0, "village")


def test_a_crash_in_the_battle_leaves_an_attack_that_was_made(desk):
    game = WarAttackGame()
    game.battle.interrupt_tap_in = "battle"
    with pytest.raises(KeyboardInterrupt):
        desk.attack(game)
    result = read_list(desk.directory).result
    note = json.loads(next(desk.directory.glob("war_attack.*.json")).read_text(encoding="utf-8"))
    assert result.code is TargetCode.ATTACK_UNSURE
    assert (note["begun"], note["reason"]) == (True, "cut off")


# -- the switches ------------------------------------------------------------------------------
def test_dry_goes_up_to_the_button_and_does_not_tap_it(desk):
    desk.mode = DRY
    game = WarAttackGame()
    assert desk.attack(game) is TargetCode.FOUND and desk.exit == 0
    assert (game.struck, game.place) == (0, "village") and desk.note is None


def test_without_the_key_nothing_is_done_and_the_pick_stays(desk):
    desk.mode = WarAttack.OFF
    desk.seed(header=BATTLE)
    game, pick = WarAttackGame(), desk.pick(6)
    with pytest.raises(InputError, match="needs"):
        desk.run(game, "--target", pick, "--attack")
    assert game.taps == [] and desk.connected == 0
    # And without the flag the key alone attacks nothing.
    desk.mode = ON
    assert desk.run(game, "--target", pick) == 0
    assert (game.struck, game.place) == (0, "village")


@pytest.mark.parametrize("argv", [["--list"], ["--look"], ["--friend", "3", "--target", "4"]])
def test_the_flag_belongs_to_a_pick(desk, argv):
    with pytest.raises(InputError, match="--target ID"):
        desk.run(WarAttackGame(), *argv, "--attack")


def test_a_stop_is_obeyed_up_to_the_button_and_not_in_the_battle(desk):
    game = WarAttackGame()
    game.after = lambda _n: game.panel == 6 and desk.ask(ControlAction.STOP)
    assert desk.attack(game) is TargetCode.STOPPED
    assert (game.struck, game.place) == (0, "village")
    game = WarAttackGame()
    game.after = lambda _n: game.struck and desk.ask(ControlAction.STOP)
    assert desk.attack(game) is TargetCode.ATTACKED


def test_the_key_is_off_by_default_and_read_strictly(tmp_path):
    assert war_config(root=Path(cocbot.__file__).parents[2]).attack in WarAttack
    assert parse_war({"attack": "dry"}).attack is DRY
    for raw in ({"attack": True}, {"attack": "yes"}, {}, {"attack": "on", "gems": 1}):
        with pytest.raises(ConfigError):
            parse_war(raw)
    (tmp_path / "config").mkdir()
    default = Path(cocbot.__file__).parents[2] / "config" / "default.toml"
    (tmp_path / "config" / "default.toml").write_bytes(default.read_bytes())
    assert war_config(root=tmp_path).attack is WarAttack.OFF
    (tmp_path / "config" / "local.toml").write_text('[war]\nattack = "on"\n', encoding="utf-8")
    assert war_config(root=tmp_path).attack is ON


# -- the pieces --------------------------------------------------------------------------------
@pytest.mark.parametrize("color", [(0.35, 0.75, 1.0), (0.3, 0.3, 1.0), (0.4, 1.0, 0.7)])
def test_a_lit_button_of_any_colour_is_found_by_its_word(color):
    game = WarAttackGame(place="enemy", color=color)
    game.panel = 6
    frame = game.screenshot()
    assert attack_button(frame) == Point(672, 605)
    assert attack_button((frame * 0.6).astype(frame.dtype)) is None  # something lies over it


def test_other_buttons_are_not_attack():
    game = WarAttackGame(place="enemy", button_look="grey")
    game.panel = 6
    assert attack_button(game.screenshot()) is None
    assert attack_button(panel_frame(6)) is None
    assert attack_button(panel_frame(6, button=False)) is None
    frame = game.screenshot()
    frames.put(frame, frames.template("war_scout/scout.png"), Point(642, 595))
    assert attack_button(frame) is None
    frame[560:650, 560:822] = 255
    assert attack_button(frame) is None


def test_the_lit_word_of_the_ranked_question_is_the_same_word():
    """The only lit "Attack!" the game was seen with: green, and 1.4 times as big."""
    frame = panel_frame(6, header="battle")
    frame[570:640, 680:820] //= 3
    frames.put(frame, frames.template("ranked/confirm_attack.png"), Point(616, 590))
    assert attack_button(frame) is not None


def test_a_note_is_made_once(tmp_path):
    pick = WarPick("a" * 32, "b" * 32, "c" * 64, 4, 1000.0)
    note = begin_note(tmp_path, pick, 1001.0)
    assert read_note(tmp_path, pick.id) == note
    with pytest.raises(NoteError, match="attacked before"):
        begin_note(tmp_path, pick, 1002.0)
    write_json(note_path(tmp_path, pick.id), {"version": 9})
    assert read_note(tmp_path, pick.id) is None


def test_the_buttons_of_the_way_are_known_and_harmless():
    scout = frames.shipped_scout_layout()
    buttons = war_attack.war_buttons(scout, Point(672, 605), lambda _f: True)
    assert set(buttons) == {
        "ranked_start", "war_window", "ranked_confirm", "ranked_cancel", "close_window",
        "close_menu",
    }  # fmt: skip
    chat = Region(12, 328, 96, 94)
    for button in buttons.values():
        assert not (chat.x <= button.tap.x < chat.x + chat.w and button.tap.y < 422)


# -- the panel ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("allowed", "phase", "flags", "asks"),
    [
        (ON, ListPhase.BATTLE, ["--attack"], "ATTACK no. 4"),
        (DRY, ListPhase.BATTLE, ["--attack"], "Look at no. 4"),
        (WarAttack.OFF, ListPhase.BATTLE, [], "Look at no. 4"),
        (ON, ListPhase.PREPARATION, [], "Look at no. 4"),
        (ON, ListPhase.UNKNOWN, [], "Look at no. 4"),
    ],
)
def test_the_panel_attacks_only_when_allowed_and_on_the_battle_day(
    tmp_path, allowed, phase, flags, asks
):
    rig = Rig(tmp_path)
    rig.desk._attack = allowed
    rig.key("3")
    rig.job_runs()
    bases = tuple(WarBase(n, 2, f"Gegner{n}") for n in range(1, 11))
    write_list(
        tmp_path, WarList(new_id(), "0" * 64, rig.world.now, phase, None, False, True, bases)
    )
    rig.job_ends()
    does = "ATTACKS the one you pick" in rig.screen.text
    assert does == (asks == "ATTACK no. 4")
    asked = rig.key("4", "\r")
    assert asks in asked and ("Nothing is attacked." in asked) == (not does)
    assert read_pick(tmp_path) is None and len(rig.started) == 1
    text = rig.key("j")
    assert rig.started[1:] == [["war", "--target", read_pick(tmp_path).id, *flags]]
    assert ("then attacking it once" in text) == does
    result = TargetResult(read_pick(tmp_path).id, TargetCode.ATTACKED, rig.world.now, 4, 2, 71)
    rig.job_runs()
    write_result(tmp_path, read_list(tmp_path).list_id, result)
    assert "attacked: 2 of 3 stars, 71%." in rig.job_ends()
