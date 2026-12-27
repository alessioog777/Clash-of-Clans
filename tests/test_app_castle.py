"""The switch "Ask the clan for troops" of the window, from the click to the run."""

from test_panel import World

from cocbot.app_view import ViewChoices
from cocbot.cli import build_parser
from cocbot.control import make_control
from cocbot.control_files import write_state
from cocbot.panel_run import Earlier, Mode


def castle_flags(world: World) -> list[str]:
    return [word for word in world.started[-1] if "castle" in word]


def test_every_run_gets_the_choice_of_the_user(tmp_path):
    choices, world = ViewChoices(tmp_path / "view.json"), World(tmp_path)
    world.runs._castle = choices.castle
    world.runs.start(Mode.FARM)
    assert castle_flags(world) == []  # nothing chosen: ``[castle] enabled`` counts
    assert build_parser().parse_args(["run"]).castle is None
    for wanted, flag in ((True, "--castle"), (False, "--no-castle")):
        assert choices.choose({"name": "castle", "value": wanted})
        assert ViewChoices(tmp_path / "view.json").castle() is wanted  # remembered
        world.runs.start(Mode.FARM)
        assert castle_flags(world) == [flag]
        world.runs.start_again(Earlier(("--attack",), False, "x"))
        assert castle_flags(world) == [flag]
        assert build_parser().parse_args(["run", flag]).castle is wanted
    world.runs.start_war("--list")
    assert castle_flags(world) == []


def test_a_run_started_again_gets_the_newest_choice_only(tmp_path):
    """After an update or a look at the clan war: never the switch of the run before."""
    world = World(tmp_path)
    args = build_parser().parse_args(["run", "--attack", "--castle"])
    with make_control(tmp_path, args) as control:
        state = control.state
    world.locked = True
    write_state(tmp_path, state)
    earlier = world.runs.earlier()
    assert earlier is not None and earlier.flags == ("--attack",)
    world.runs._castle = lambda: False
    world.runs.start_again(earlier)
    assert castle_flags(world) == ["--no-castle"]


def test_only_yes_and_no_are_taken(tmp_path):
    choices = ViewChoices(tmp_path / "view.json")
    for value in ("on", 1, [], {}):
        assert choices.choose({"name": "castle", "value": value}) is False
    assert choices.castle() is None
