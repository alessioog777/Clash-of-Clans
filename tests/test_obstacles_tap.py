"""The obstacle routine's only way to tap: the rule and the budget of each kind."""

import pytest
from fakes import FakeClock, FakeDevice
from frames import SIZE, shipped_layout, texture

from cocbot.geometry import Point, Region
from cocbot.handlers import DryRunDevice
from cocbot.obstacles_bar import ObstacleBar
from cocbot.obstacles_tap import DryStop, ObstacleError, ObstacleTapper

BUSH, GRASS, REMOVE = Point(500, 300), Point(700, 300), Point(547, 605)


def bar(tap: Point | None = REMOVE, **changes) -> ObstacleBar:
    values = {
        "title": "bush", "removes": 1, "tap": tap, "body": True, "price": 250, "red": False,
        "resource": "elixir", "gem": False, "hammer": False, "others": 0,
        "blue": (Region(606, 559, 93, 89),),
    }  # fmt: skip
    return ObstacleBar(**{**values, **changes})


class Rig:
    def __init__(self, limit: int = 2, dry: bool = False) -> None:
        self.device = FakeDevice([texture()], SIZE)
        self.clock = FakeClock()
        used = DryRunDevice(self.device) if dry else self.device
        self.tapper = ObstacleTapper(
            used, shipped_layout().collect, limit,
            sleep=self.clock.sleep, clock=self.clock, after_tap_s=0.8,
        )  # fmt: skip

    def select(self) -> None:
        self.tapper.pause("obstacle")
        self.tapper.obstacle("bush", BUSH)

    @property
    def sent(self) -> list:
        return [action[1] for action in self.device.actions if action[0] == "tap"]


def test_an_obstacle_above_the_map_may_be_tapped_but_no_grass_and_no_hud():
    tapper, tree = Rig().tapper, Point(705, 48)
    assert tapper.map_problem(tree) == ""
    assert tapper.map_problem(tree, "deselect")
    for hud in (Point(180, 60), Point(1060, 34), Point(705, 20), Point(960, 75)):
        assert tapper.map_problem(hud)


def test_a_whole_removal():
    rig = Rig()
    rig.select()
    rig.tapper.remove(bar())
    assert rig.sent == [BUSH, REMOVE]
    assert rig.tapper.taps == ["obstacle", "remove"]


def test_remove_needs_a_selected_obstacle_and_goes_out_once():
    rig = Rig()
    with pytest.raises(ObstacleError, match="never twice"):
        rig.tapper.remove(bar())
    rig.select()
    rig.tapper.remove(bar())
    rig.clock.advance(60)
    with pytest.raises(ObstacleError, match="never twice"):
        rig.tapper.remove(bar())
    rig.select()
    rig.tapper.deselect(GRASS)
    with pytest.raises(ObstacleError, match="never twice"):
        rig.tapper.remove(bar())
    assert rig.sent.count(REMOVE) == 1


@pytest.mark.parametrize(
    "wrong",
    [
        bar(None),
        bar(removes=2),
        bar(body=False),
        bar(Point(547, 500)),
        bar(Point(585, 605)),
        bar(Point(653, 605)),
        bar(Point(200, 605), blue=()),
        bar(Point(1070, 605), blue=()),
    ],
)
def test_a_remove_outside_its_rule_is_never_sent(wrong):
    rig = Rig()
    rig.select()
    with pytest.raises(ObstacleError):
        rig.tapper.remove(wrong)
    assert rig.sent == [BUSH]


@pytest.mark.parametrize(
    "point",
    [
        Point(1100, 650),  # the shop
        Point(1100, 170),  # the gems
        Point(1100, 380),  # Free!
        Point(60, 650),  # Battle
        Point(500, 20),  # above the strip over the safe region
    ],
)
def test_map_taps_keep_off_the_hud(point):
    rig = Rig()
    with pytest.raises(ObstacleError):
        rig.tapper.obstacle("bush", point)
    with pytest.raises(ObstacleError):
        rig.tapper.deselect(point)
    assert rig.sent == []


@pytest.mark.parametrize("point", [Point(427, 568), Point(547, 605), Point(600, 540)])
def test_an_obstacle_where_a_bar_would_open_is_tapped_but_grass_there_is_not(point):
    # While something is selected a tap there lands on a button of its bar.
    rig = Rig()
    with pytest.raises(ObstacleError, match="of a selection"):
        rig.tapper.deselect(point)
    rig.tapper.obstacle("tree", point)
    assert rig.sent == [point]


def test_the_budgets_end_a_call():
    rig = Rig(limit=1)
    for _ in range(4):
        rig.select()
    rig.clock.advance(5)
    with pytest.raises(ObstacleError, match="budget"):
        rig.tapper.obstacle("bush", BUSH)
    for _ in range(5):
        rig.tapper.pause("deselect")
        rig.tapper.deselect(GRASS)
    rig.clock.advance(5)
    with pytest.raises(ObstacleError, match="budget"):
        rig.tapper.deselect(GRASS)


def test_two_taps_of_one_kind_are_two_seconds_apart():
    rig = Rig()
    rig.select()
    with pytest.raises(ObstacleError, match="less than"):
        rig.tapper.obstacle("bush", BUSH)
    rig.tapper.pause("obstacle")
    assert rig.clock() == pytest.approx(2.0)
    rig.tapper.obstacle("bush", BUSH)


def test_a_dry_device_ends_the_call_at_its_first_tap():
    rig = Rig(dry=True)
    with pytest.raises(DryStop):
        rig.tapper.obstacle("bush", BUSH)
    assert rig.sent == []
