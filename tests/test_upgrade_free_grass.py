"""The deselect on a village whose view the probes do not find (live 21.12. 21:48).

``tests/data/upgrade/free_bar_live.png`` is Region(330, 515, 540, 145) and
``free_grass_live.png`` Region(900, 420, 170, 130) of
``captures/20261221-214848-443_menu_not_home.png``: after the menu's X and the zoom-out
the bar of the selected "Wall (Level 10)" (Info, Select Row, Upgrade More, 250 000 gold
and elixir) and the open grass right of the village. Checked by eye: no name. They are
pasted on a synthetic village without the view probes (``upgrade_rig.zoomed``).
"""

from dataclasses import dataclass, field

import frames
import upgrade_rig as ur
from fakes import FakeClock

from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_free_grass import free_at, free_grass
from cocbot.upgrade_layout import map_point_problem
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import ANY, UpgradeTapper
from cocbot.upgrade_vision import selection

BAR_AT, GRASS_AT = Point(330, 515), Point(900, 420)
GRASS = Region(900, 420, 170, 130)
SAFE, EXCLUSIONS = Region(120, 115, 960, 540), ()


def village(*, bar: bool, grass_at: Point | None = GRASS_AT) -> Frame:
    frame = ur.zoomed(0)
    if grass_at is not None:
        frames.put(frame, frames.data("upgrade/free_grass_live.png"), grass_at)
    if bar:
        frames.put(frame, frames.data("upgrade/free_bar_live.png"), BAR_AT)
    return frame


@dataclass
class Game:
    """The wall stays selected until a tap lands on the open grass (``grass``)."""

    grass: Region = GRASS
    grass_at: Point | None = GRASS_AT
    selected: bool = True
    taps: list[Point] = field(default_factory=list)
    wheels: list[int] = field(default_factory=list)

    def screenshot(self) -> Frame:
        return village(bar=self.selected, grass_at=self.grass_at)

    def wheel(self, point: Point, notches: int) -> None:
        self.wheels.append(notches)

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        g = self.grass
        if g.x <= point.x < g.x + g.w and g.y <= point.y < g.y + g.h:
            self.selected = False


def menu_home(window_config, game: Game) -> MenuHome:
    clock = FakeClock()
    files = load_upgrade_files(ur.upgrade_config(window_config))
    tapper = UpgradeTapper(
        game, frames.shipped_classifier(), files.layout, files.village.collect, clock, cost_cap=0
    )
    return MenuHome(tapper, files.layout.size, sleep=clock.sleep, clock=clock, after_tap_s=1.0)


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


# -- the spot ----------------------------------------------------------------------------


def test_the_live_village_shows_the_wall_selected_and_open_grass_beside_it():
    frame = village(bar=True)
    assert selection(frame) == "wall"
    spot = free_grass(frame, SAFE, EXCLUSIONS)
    assert spot is not None and inside(spot, GRASS)
    assert free_at(frame, spot)


def test_without_open_grass_there_is_no_spot():
    assert free_grass(village(bar=True, grass_at=None), SAFE, EXCLUSIONS) is None


def grass_over(region: Region) -> Frame:
    """A village without the bar whose ``region`` is covered with the live grass."""
    frame = village(bar=False, grass_at=None)
    tile = frames.data("upgrade/free_grass_live.png")[10:110, 20:150]
    for y in range(region.y, region.y + region.h, tile.shape[0]):
        for x in range(region.x, region.x + region.w, tile.shape[1]):
            part = tile[: region.y + region.h - y, : region.x + region.w - x]
            frame[y : y + part.shape[0], x : x + part.shape[1]] = part
    return frame


def test_grass_under_a_button_or_the_bar_is_never_a_spot():
    collect = frames.shipped_layout().collect
    safe, exclusions = collect.safe_region, collect.exclusions
    for region in (
        Region(1085, 230, 115, 300),  # the Free! offer and right of the safe region
        Region(950, 540, 250, 210),  # the builder counters and Build
        Region(0, 300, 150, 450),  # chat and Battle
        Region(140, 555, 110, 195),  # the event arrow
        Region(260, 505, 680, 160),  # the bar row and the banner band of a selection
        Region(900, 100, 300, 140),  # the gems and the resource counters
    ):
        assert free_grass(grass_over(region), safe, exclusions) is None, region
    spot = free_grass(grass_over(Region(0, 0, 1200, 750)), safe, exclusions)
    assert spot is not None
    for dx in (-20, 0, 20):
        for dy in (-20, 0, 20):
            corner = Point(spot.x + dx, spot.y + dy)
            assert map_point_problem(corner, safe, exclusions) == ""


# -- the deselect ------------------------------------------------------------------------


def test_the_menu_gets_home_on_a_view_the_probes_do_not_find(window_config, caplog):
    game = Game()
    home = menu_home(window_config, game)
    with caplog.at_level("INFO", logger="cocbot.upgrade"):
        assert home.ensure() == ""
    assert game.wheels == [-10]
    assert len(game.taps) == 1 and inside(game.taps[0], GRASS)
    assert not game.selected
    assert "event=menu_deselect_free" in caplog.text
    assert "target=free_grass" in caplog.text


def test_without_open_grass_nothing_is_tapped_and_the_selection_is_reported(window_config):
    game = Game(grass_at=None)
    why = menu_home(window_config, game).ensure()
    assert why.startswith("the selection stayed: the deselect was withheld")
    assert "no open grass" in why
    assert game.taps == []


def test_a_tap_that_leaves_the_bar_is_reported(window_config):
    # The grass tap does not deselect (the game ignores it): the bar is still there.
    game = Game(grass=Region(0, 0, 0, 0))
    why = menu_home(window_config, game).ensure()
    assert why == "after the deselect: a wall is selected"
    assert len(game.taps) == 1


def test_the_free_deselect_needs_a_selection(window_config):
    game = Game(selected=False)
    tapper = menu_home(window_config, game).tapper
    outcome = tapper.deselect_free(selected=ANY)
    assert not outcome.sent and outcome.why == "nothing is selected"
    assert game.taps == []
