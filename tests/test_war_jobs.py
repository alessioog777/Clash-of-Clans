"""``cocbot war --list`` and ``--target`` against the offline game, from the command down."""

import json
import time
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest
from frames import shipped_classifier
from war_game import inside, map_frame
from war_team_frames import NAMES, team_frame
from war_team_game import MANY, NEVER, TeamGame

import cocbot
from cocbot import cli, war_cli, war_list, war_target
from cocbot.config import load_config
from cocbot.control_files import (
    ControlAction,
    Phase,
    new_id,
    read_request,
    read_state,
    write_request,
)
from cocbot.errors import AdbError, InputError
from cocbot.geometry import Point
from cocbot.war_files import (
    LIST_FILE,
    PICK_FILE,
    ListPhase,
    TargetCode,
    read_list,
    read_pick,
    write_list,
    write_pick,
)
from cocbot.war_layout import BASE_TAPS, TEAM_SWIPE
from cocbot.war_look import war_details
from cocbot.war_names import NameText
from cocbot.war_tap import KINDS, SWIPE, SWIPES, WarError, WarTapper, check_point
from cocbot.war_team import clan_names, defenses_button, enemy_team_button, war_panel

NOW = 1_800_000_000.0


# What a list job leaves behind, by its game: reading takes seconds, so each is read once.
_READ: dict[str, dict[str, bytes]] = {}


class Desk:
    """The command with its folder; ``saved`` are the labels of the frames it kept."""

    def __init__(self, directory: Path, monkeypatch) -> None:
        self.directory = directory
        self.now = NOW
        self.saved: list[str] = []
        self.locks: list[str] = []
        self.connected = 0
        config = load_config()
        self.config = replace(config, logging=replace(config.logging, dir=directory))
        save = lambda _dir: lambda _frame, label: self.saved.append(label)  # noqa: E731
        monkeypatch.setattr(war_cli, "dump_saver", save)
        monkeypatch.setattr(war_cli.time, "time", lambda: self.now)
        monkeypatch.setattr(
            war_cli, "names_as_text", lambda crops: [NameText("Beispiel", True)] * len(crops)
        )

    def run(self, game: TeamGame, *argv: str) -> int:
        def connect():
            self.connected += 1
            return game

        return war_cli.cmd_war(
            cli.build_parser().parse_args(["war", *argv]), self.config, shipped_classifier(),
            connect, lambda what: self.locks.append(what) or nullcontext(),
            game.clock.sleep, game.clock,
        )  # fmt: skip

    def list(self, **game: object):
        assert self.run(TeamGame(**game), "--list") == 0
        return read_list(self.directory)

    def seed(self, **game: object) -> None:
        """The files of a list that was read before, for the tests of the target."""
        key = repr(sorted(game.items()))
        if key not in _READ:
            self.list(**game)
            files = [path for path in self.directory.rglob("*") if path.is_file()]
            _READ[key] = {str(p.relative_to(self.directory)): p.read_bytes() for p in files}
            return
        for name, data in _READ[key].items():
            path = self.directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def pick(self, number: int) -> str:
        return write_pick(self.directory, read_list(self.directory), number, self.now).id

    def target(self, game: TeamGame, number: int) -> TargetCode:
        pick = self.pick(number)
        code = self.run(game, "--target", pick)
        result = read_list(self.directory).result
        assert result.pick_id == pick and (code == 0) is (result.code is TargetCode.FOUND)
        assert result.number == number
        return result.code

    def ask(self, action: ControlAction) -> None:
        write_request(self.directory, read_state(self.directory).run_id, action, self.now)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return Desk(tmp_path, monkeypatch)


# -- the list --------------------------------------------------------------------------------


def test_the_list_of_ten_enemies(desk, capsys):
    game = TeamGame(stars={3: 2, 7: 0})
    assert desk.run(game, "--list") == 0
    war = read_list(desk.directory)
    assert game.place == "village" and desk.locks == ["reading the clan war"]
    assert [(b.number, b.stars) for b in war.bases] == [
        (n, {3: 2, 7: 0}.get(n, 3)) for n in range(1, 11)
    ]
    assert war.complete and war.bases[0].name == "Beispiel"
    assert (war.phase, war.at, war.result) == (ListPhase.ENDED, NOW, None)
    state = read_state(desk.directory)
    assert (state.war, state.phase, state.reason) == (True, Phase.STOPPED, "war:done")
    assert "enemies: 10 complete=True" in capsys.readouterr().out
    assert len(list((desk.directory / "war" / war.list_id).glob("name_*.png"))) == 10


def test_a_list_of_thirty_is_scrolled_to_its_end(desk):
    game = TeamGame(names=MANY)
    assert desk.run(game, "--list") == 0
    war = read_list(desk.directory)
    assert [b.number for b in war.bases] == list(range(1, 31)) and war.complete
    assert game.place == "village" and len(game.swipes) < SWIPES


@pytest.mark.parametrize("header", ["ended", "preparation", "battle", "strange"])
def test_the_list_is_never_armed(desk, header):
    """No picture proves that we are in the line-up."""
    war = desk.list(header=header)
    assert war.armed is False and war.complete
    assert war.phase.value == {"strange": "unknown"}.get(header, header)
    assert war.spectator is (True if header in ("preparation", "battle") else None)
    assert ("war_phase" in desk.saved) is (header == "strange")


def test_a_swallowed_swipe_where_a_row_stands_like_the_last_one_is_no_end(desk):
    """With thirty enemies row 10 stands after two swipes where the last row ends."""
    game = TeamGame(names=MANY)
    real, game.swipe = game.swipe, lambda *a: None
    calls = iter(range(100))
    game.swipe = lambda *a: None if next(calls) == 2 else real(*a)
    desk.run(game, "--list")
    assert len(read_list(desk.directory).bases) == 30


def test_a_list_that_does_not_move_is_marked_incomplete(desk):
    war = desk.list(fault="no_scroll")
    assert [b.number for b in war.bases] == [1] and not war.complete
    assert "war_team" in desk.saved


def test_a_doubtful_name_is_marked_and_an_unread_one_is_none(desk, monkeypatch):
    texts = [NameText("Eins", True), NameText("Zwei\x1b[2J", False), NameText()]
    monkeypatch.setattr(war_cli, "names_as_text", lambda crops: (texts * 4)[: len(crops)])
    assert [b.name for b in desk.list().bases[:3]] == ["Eins", "Zwei[2J ?", None]


@pytest.mark.parametrize(
    ("game", "reason", "saved"),
    [
        ({"fault": "strange"}, "war:unreadable", ["war_unexpected"]),
        ({"fault": "strange_details"}, "war:unreadable", ["war_unexpected"]),
        ({"button": False}, "war:no_button", []),
        ({"place": "popup"}, "war:skipped", []),
        ({"names": ()}, "war:unreadable", ["war_team"]),
    ],
)
def test_no_list_from_a_screen_that_is_not_known(desk, game, reason, saved):
    game = TeamGame(**game)
    assert desk.run(game, "--list") == 1
    assert read_list(desk.directory) is None and desk.saved == saved
    assert game.place in ("village", "popup")
    assert read_state(desk.directory).reason == reason


def test_the_tab_that_was_open_last_is_no_problem(desk):
    game = TeamGame()
    real = game._go

    def go(there):
        real(there)
        if there == "details" and game.tab == "stats":
            game.tab = "defenses"

    game._go = go
    assert desk.run(game, "--list") == 0
    assert read_list(desk.directory).complete


def test_pictures_of_old_lists_are_thrown_away(desk, monkeypatch):
    desk.now = time.time()
    first = desk.list()
    folder = desk.directory / "war"
    (folder / "mine").mkdir()
    assert (folder / first.list_id).is_dir()
    monkeypatch.setattr(war_list, "KEEP_S", -1e12)
    second = desk.list()
    assert first.list_id != second.list_id
    assert {p.name for p in folder.iterdir()} == {"mine", second.list_id}


# -- the target -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("number", "header"), [(1, "ended"), (3, "ended"), (10, "ended"), (4, "preparation")]
)
def test_the_chosen_base_is_opened_and_nothing_more(desk, number, header):
    desk.seed(header=header)
    game = TeamGame(header=header)
    shown = []
    save = lambda frame, label: shown.append((label, war_panel(frame)))  # noqa: E731
    war_cli.dump_saver = lambda _dir: save  # undone by the fixture's monkeypatch
    assert desk.target(game, number) is TargetCode.FOUND
    assert [(label, panel.number) for label, panel in shown] == [("war_panel", number)]
    assert game.place == "village"
    # From base 1, 2 or 3 one arrow per number, and never an arrow back.
    assert _arrows(game) == max(0, number - 3)


def test_a_base_far_down_a_long_list(desk):
    desk.seed(names=MANY)
    game = TeamGame(names=MANY)
    assert desk.target(game, 11) is TargetCode.FOUND and game.place == "village"


def test_the_arrow_to_the_left(desk, monkeypatch):
    desk.seed()
    monkeypatch.setattr(war_target, "BASE_TAPS", {3: BASE_TAPS[3]})
    game = TeamGame()
    assert desk.target(game, 1) is TargetCode.FOUND and _arrows(game) == 2


def test_another_base_than_the_tapped_one_ends_it(desk):
    desk.seed()
    game = TeamGame()
    real = game._on_enemy_map
    game._on_enemy_map = lambda point: (
        real(point) if game.panel else setattr(game, "panel", 6) or "enemy"
    )
    assert desk.target(game, 3) is TargetCode.NOT_REACHED and _arrows(game) == 0
    assert game.place == "village" and desk.saved == ["war_unexpected"]


def test_another_name_in_the_panel_is_not_called_found(desk):
    desk.seed()
    game = TeamGame(titles={3: "Waldemar"})
    assert desk.target(game, 3) is TargetCode.NAME_UNSURE
    assert game.place == "village" and desk.saved == ["war_panel"]


def test_a_name_of_emoji_can_be_chosen_but_is_not_confirmed(desk):
    names = (*NAMES[:4], "*Lilie", *NAMES[5:])
    desk.seed(names=names)
    assert read_list(desk.directory).complete
    assert desk.target(TeamGame(names=names), 5) is TargetCode.NAME_UNSURE
    changed = (*NAMES[:4], "*Rose", *NAMES[5:])
    assert desk.target(TeamGame(names=changed), 5) is TargetCode.OTHER_NAME


def _arrows(game: TeamGame) -> int:
    return sum(610 < tap.y < 625 and 300 < tap.x < 900 for tap in game.taps)


@pytest.mark.parametrize(("fault", "arrows"), [("jump", 1), ("dead_arrow", 2)])
def test_another_number_after_the_arrow_ends_it(desk, fault, arrows):
    desk.seed()
    game = TeamGame(fault=fault)
    assert desk.target(game, 8) is TargetCode.NOT_REACHED and _arrows(game) == arrows
    assert game.place == "village" and desk.saved == ["war_unexpected"]


def test_the_arrows_get_one_tap_per_enemy(desk):
    """An arrow that answers every other tap only would go on far longer."""
    desk.seed()
    game = TeamGame()
    real, swallow = game._on_enemy_map, iter([True, False] * 50)
    game._on_enemy_map = lambda point: (
        "enemy" if game.panel and next(swallow) else real(point)
    )  # fmt: skip
    assert desk.target(game, 10) is TargetCode.NOT_REACHED
    assert _arrows(game) == 10 and game.place == "village"


@pytest.mark.parametrize("fault", ["strange_panel", "no_panel", "strange_details"])
def test_an_unknown_screen_on_the_way_to_the_base(desk, fault):
    desk.seed()
    game = TeamGame(fault=fault)
    assert desk.target(game, 2) is TargetCode.UNKNOWN_SCREEN
    assert game.place == "village" and desk.saved == ["war_unexpected"]


def test_a_changed_name_is_not_opened(desk):
    desk.seed()
    names = (*NAMES[:4], "Waldemar", *NAMES[5:])
    game = TeamGame(names=names)
    assert desk.target(game, 5) is TargetCode.OTHER_NAME
    assert not any(inside(tap, _around(BASE_TAPS[n])) for tap in game.taps for n in BASE_TAPS)
    assert desk.target(TeamGame(names=names), 4) is TargetCode.FOUND


def _around(point: Point):
    from cocbot.geometry import Region

    return Region(point.x - 9, point.y - 9, 18, 18)


def test_another_war_and_touched_pictures(desk):
    desk.seed()
    war = read_list(desk.directory)
    assert desk.target(TeamGame(clans=("ALPHA", "GAMMA")), 5) is TargetCode.OTHER_WAR
    crops = desk.directory / "war" / war.list_id
    # Pictures of the war that is shown now, but not those the list was made with.
    game = TeamGame(place="own", clans=("ALPHA", "GAMMA"))
    for name, picture in zip(("ours", "theirs"), clan_names(game.screenshot()), strict=True):
        (crops / f"clan_{name}.png").write_bytes(war_list.png(picture))
    assert desk.target(game, 5) is TargetCode.OTHER_WAR and game.place == "village"


def test_a_shorter_list_does_not_have_the_number(desk):
    desk.seed()
    assert desk.target(TeamGame(names=NAMES[:5]), 9) is TargetCode.NOT_REACHED


def test_a_pick_is_good_for_one_use_and_five_minutes(desk, capsys):
    desk.seed()
    pick = desk.pick(4)
    assert desk.run(TeamGame(), "--target", pick) == 0
    game = TeamGame()
    assert desk.run(game, "--target", pick) == 1
    assert game.looks == 0 and "target: used" in capsys.readouterr().out
    # How the pick ended is not covered up by the second try.
    assert read_list(desk.directory).result.code is TargetCode.FOUND
    pick = desk.pick(4)
    desk.now += 301
    assert desk.run(game, "--target", pick) == 1 and game.looks == 0
    assert read_list(desk.directory).result.code is TargetCode.EXPIRED
    assert read_state(desk.directory).phase is Phase.STOPPED


def test_a_pick_of_an_earlier_list_is_refused(desk):
    desk.seed()
    pick = desk.pick(4)
    write_list(desk.directory, replace(read_list(desk.directory), list_id=new_id()))
    game = TeamGame()
    assert desk.run(game, "--target", pick) == 1 and game.looks == 0
    assert read_list(desk.directory).result.code is TargetCode.OTHER_LIST


def test_nothing_happens_without_a_pick(desk):
    connected = desk.connected
    assert desk.run(TeamGame(), "--target", new_id()) == 1
    with pytest.raises(InputError):
        desk.run(TeamGame(), "--target", "4")
    assert desk.connected == connected


def test_the_pick_is_used_up_before_anything_is_done(desk):
    desk.seed()
    pick = desk.pick(4)
    game = TeamGame()

    def screenshot():
        assert read_pick(desk.directory) is None and not (desk.directory / PICK_FILE).exists()
        raise AdbError("no picture")

    game.screenshot = screenshot
    with pytest.raises(AdbError):
        desk.run(game, "--target", pick)
    # The panel still gets its answer.
    assert read_list(desk.directory).result.code is TargetCode.FAILED


# -- a stop in between --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "action"),
    [*((at, ControlAction.STOP) for at in (1, 3, 5, 6, 10)), (4, ControlAction.PAUSE)],
)
def test_a_stop_is_obeyed_between_two_inputs(desk, at, action):
    game = TeamGame()
    game.after = lambda count: desk.ask(action) if count == at else None
    desk.run(game, "--list")
    assert game.place == "village"
    state = read_state(desk.directory)
    assert state.phase is Phase.STOPPED and state.request_done
    assert state.request_id == read_request(desk.directory).id, "the panel sees it was heard"
    if at < 10:  # with the tenth input the list is read
        assert read_list(desk.directory) is None and state.reason == "war:stopped"
        assert len(game.taps) + len(game.swipes) <= at + 2  # only the way home


def test_a_stop_while_the_base_is_looked_for(desk):
    desk.seed()
    for at in (2, 8, 10, 12):
        game = TeamGame()
        game.after = lambda count, at=at: desk.ask(ControlAction.STOP) if count == at else None
        assert desk.target(game, 8) is TargetCode.STOPPED and game.place == "village"


# -- the tapper ----------------------------------------------------------------------------------


def _middle(region) -> Point:
    return Point(region.x + region.w // 2, region.y + region.h // 2)


@pytest.mark.parametrize("name", NEVER)
def test_no_kind_of_tap_reaches_a_forbidden_button(name):
    """Every point of the button, for every kind."""
    region = NEVER[name]
    for kind in KINDS:
        for x in range(region.x, region.x + region.w, 6):
            for y in range(region.y, region.y + region.h, 5):
                with pytest.raises(WarError):
                    check_point(kind, Point(x, y))


def test_the_new_buttons_are_where_the_tapper_allows_them():
    game = TeamGame(place="enemy", panel=6)
    panel = war_panel(game.screenshot())
    check_point("panel_left", panel.left)
    check_point("panel_right", panel.right)
    check_point("war_details", war_details(map_frame(False)))
    check_point("enemy_team", enemy_team_button(TeamGame(place="details").screenshot()))
    check_point("defenses", defenses_button(team_frame(tab="attacks")))
    for number, point in BASE_TAPS.items():
        check_point(f"base_{number}", point)
    # An area is open to the kinds of its own button only.
    for kind in ("view_map", "base_3", "panel_left", "war_details"):
        with pytest.raises(WarError):
            check_point(kind, panel.right)
    with pytest.raises(WarError):
        check_point("panel_right", war_details(map_frame(False)))


def test_a_swipe_has_a_budget_and_a_limit_only_goes_down():
    game = TeamGame(place="details", tab="defenses")
    tapper = WarTapper(game, game.clock.sleep)
    for _ in range(SWIPES):
        tapper.swipe_team()
    with pytest.raises(WarError, match="budget"):
        tapper.swipe_team()
    assert set(game.swipes) == {TEAM_SWIPE} and tapper.sent == [SWIPE] * SWIPES
    tapper.limit("panel_right", 2)
    tapper.limit("panel_right", 40)
    assert tapper.left("panel_right") == 2


def test_only_one_module_of_the_war_can_attack():
    folder = Path(cocbot.__file__).parent
    for path in [*folder.glob("war_*.py"), folder / "panel_war.py", folder / "panel_clan.py"]:
        text = path.read_text(encoding="utf-8")
        if path.name == "war_attack.py":
            continue
        # Its hand is built in one place, for ``--target ID --attack``.
        assert "cocbot.war_attack import" not in text or path.name == "war_cli.py", path.name
        for word in ("cocbot.attack", "cocbot.battle", "cocbot.scout", "cocbot.deploy"):
            assert word not in text, path.name


def test_names_stay_out_of_the_log(desk, caplog):
    with caplog.at_level("DEBUG"):
        desk.list()
        desk.target(TeamGame(), 4)
    assert "war_target" in caplog.text
    for word in ("Beispiel", *NAMES, "ALPHA", "OMEGA"):
        assert word not in caplog.text
    assert "Beispiel" in json.dumps(
        json.loads((desk.directory / LIST_FILE).read_text(encoding="utf-8"))
    )
