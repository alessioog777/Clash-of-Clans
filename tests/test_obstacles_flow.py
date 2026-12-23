"""Whole calls of the obstacle routine against ``obstacles_game``."""

import pytest
import upgrade_rig
from frames import popup_frame
from obstacles_game import A, B, C, D, ObstacleGame, config, speed_up

from cocbot.errors import SessionLocked
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.obstacles_bar import KIND_TITLES, _price
from cocbot.obstacles_result import ObstacleStatus as S
from cocbot.obstacles_state import ObstacleLog

BUSH, MUSHROOM = ("snow_bush", "bar_bush"), ("plain_mushroom", "bar_mushroom")
TRUNK = ("snow_trunk_a", "bar_one_button")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    speed_up(monkeypatch)


def at_shot(number: int, change):
    """Run ``change(game)`` right before screenshot ``number`` counted from now on."""

    def before(game):
        before.left -= 1
        if before.left == 0:
            change(game)

    before.left = number
    return before


def after_select(change, shots: int = 1):
    """``change(game)`` before the ``shots``-th frame after the first selection."""
    state = {"left": shots}

    def before(game):
        if game.selected is not None and state["left"]:
            state["left"] -= 1
            if not state["left"]:
                change(game)

    return before


def test_two_obstacles_are_removed_one_after_the_other():
    game = ObstacleGame({A: BUSH, B: MUSHROOM})
    memory = ObstacleLog(None)
    result = game.flow(memory=memory).run(3)
    assert (result.status, result.reason) == (S.REMOVED, "")
    assert [(r.title, r.price) for r in result.removed] == [("bush", 250), ("mushroom", 100)]
    assert (result.spent("elixir"), result.spent("gold")) == (350, 0)
    assert result.taps == ["obstacle", "remove", "obstacle", "remove"]
    assert game.obstacles == {} and game.selected is None
    assert game.elixir == 6_500_000 - 350
    assert memory.removed_today() == 2


def test_trunks_firs_and_trees_are_removed_too():
    game = ObstacleGame(
        {
            A: ("snow_trunk_a", "bar_trunk"),
            B: ("snow_fir", "bar_fir"),
            C: ("snow_tree", "bar_tree"),
        }
    )
    result = game.flow().run(3)
    assert result.status is S.REMOVED
    assert {(r.title, r.price) for r in result.removed} == {
        ("trunk", 1000),
        ("tree", 2000),
        ("tree", 7500),
    }
    assert game.elixir == 6_500_000 - 10_500 and game.obstacles == {}


def test_the_gem_box_and_the_large_snow_tree_are_removed():
    game = ObstacleGame({A: ("new_gem_box", "bar_gem_box"), B: ("new_tree", "bar_big_tree")})
    result = game.flow().run(3)
    assert result.status is S.REMOVED
    assert sorted((i.kind, i.price) for i in result.removed) == [
        ("gem_box", 1000),
        ("tree", 10_000),
    ]
    assert game.elixir == 6_500_000 - 11_000


def test_an_event_tree_gets_no_tap_unless_asked_for():
    game = ObstacleGame({A: ("new_clashmas_tree", "bar_clashmas_tree")})
    assert game.flow().run(3).status is S.NOTHING
    # A high price limit alone does not touch it.
    assert game.flow(config(max_price=100_000)).run(3).status is S.NOTHING
    assert game.taps == []
    result = game.flow(config(remove_event_trees=True)).run(3)
    assert [(i.kind, i.price, i.resource) for i in result.removed] == [
        ("clashmas_tree", 25_000, "gold")
    ]
    assert (game.gold, game.elixir) == (5_000_000 - 25_000, 6_500_000)


def test_the_limit_ends_the_call():
    game = ObstacleGame({A: BUSH, B: BUSH, C: BUSH})
    result = game.flow().run(1)
    assert result.status is S.REMOVED and len(result.removed) == 1 and game.removes == 1


def test_the_daily_limit_counts_across_calls():
    memory = ObstacleLog(None)
    memory.record_removal()
    game = ObstacleGame({A: BUSH, B: BUSH})
    result = game.flow(config(max_per_day=2), memory).run(3)
    assert len(result.removed) == 1
    result = game.flow(config(max_per_day=2), memory).run(3)
    assert result.reason == "the daily limit is reached" and result.taps == []


def test_a_dry_run_reads_the_bar_and_never_removes():
    game, saved, memory = ObstacleGame({A: BUSH, B: MUSHROOM}), [], ObstacleLog(None)
    result = game.flow(config(dry_run=True), memory, saved=saved).run(1)
    assert result.status is S.DRY_RUN and [w.price for w in result.would] == [250]
    assert result.taps == ["obstacle", "deselect"] and game.removes == 0
    assert game.selected is None and memory.removed_today() == 0
    ((label, crop),) = saved
    assert label == "obstacle_bar_bush" and crop.shape[:2] == (148, 960)
    # The next dry call looks at another one.
    result = game.flow(config(dry_run=True), memory).run(1)
    assert [w.title for w in result.would] == ["mushroom"]


def test_a_dry_device_sends_nothing():
    game = ObstacleGame({A: BUSH})
    result = game.flow(device=DryRunDevice(game)).run(3)
    assert result.status is S.DRY_RUN and game.actions == []


def test_a_building_is_left_and_remembered_and_the_next_target_taken():
    game = ObstacleGame({A: ("snow_bush", "bar_one_button"), B: BUSH})
    memory = ObstacleLog(None)
    result = game.flow(memory=memory).run(3)
    assert result.status is S.REMOVED and len(result.removed) == 1
    assert "deselect" in result.taps and game.selected is None
    assert memory.rejected("bush", (A.x, A.y), dry_run=False) == "not_obstacle"
    result = game.flow(memory=memory).run(3)
    assert (result.status, result.taps) == (S.NOTHING, [])


def test_a_known_title_on_a_kind_without_one_is_not_removed(monkeypatch):
    monkeypatch.delitem(KIND_TITLES, "trunk_a")
    game = ObstacleGame({C: ("snow_trunk_a", "bar_bush")})
    result = game.flow().run(3)
    assert result.status is S.NOTHING and game.removes == 0 and game.selected is None


def test_an_unknown_title_is_saved_and_its_kind_left_for_the_day(monkeypatch):
    monkeypatch.setattr("cocbot.obstacles_bar.TITLES", ())
    monkeypatch.delitem(KIND_TITLES, "trunk_a")
    game = ObstacleGame({A: ("snow_trunk_a", "bar_bush"), B: ("snow_trunk_a", "bar_bush")})
    saved, memory = [], ObstacleLog(None)
    result = game.flow(memory=memory, saved=saved).run(3)
    assert result.status is S.NOTHING and result.taps == ["obstacle", "deselect"]
    assert [label for label, _ in saved] == ["obstacle_bar_trunk_a"]
    assert game.flow(memory=memory).run(3).taps == []


def bush_price_only(frame, region):
    price = _price(frame, region)
    return price if price == 250 else None


@pytest.mark.parametrize("dry_run", [True, False])
def test_an_untitled_kind_with_an_unread_price_does_not_end_the_call(monkeypatch, dry_run):
    monkeypatch.setattr("cocbot.obstacles_bar.TITLES", ("bush",))
    monkeypatch.setattr("cocbot.obstacles_bar._price", bush_price_only)
    monkeypatch.delitem(KIND_TITLES, "trunk_a")
    trunk = ("snow_trunk_a", "bar_trunk")
    game, saved = ObstacleGame({A: trunk, B: trunk, C: trunk, D: BUSH}), []
    result = game.flow(config(dry_run=dry_run), saved=saved).run(3)
    done = result.would if dry_run else result.removed
    assert [item.title for item in done] == ["bush"]
    # One trunk was looked at, not all three, and its bar was saved.
    assert result.taps.count("obstacle") == 2 and game.selected is None
    assert "obstacle_bar_trunk_a" in [label for label, _ in saved]


def test_the_bar_of_an_unread_price_is_saved(monkeypatch):
    monkeypatch.setattr("cocbot.obstacles_bar._price", lambda *_: None)
    game, saved = ObstacleGame({A: BUSH}), []
    game.flow(saved=saved).run(1)
    assert [label for label, _ in saved] == ["obstacle_bar_bush"] and game.removes == 0


def test_three_rejected_targets_end_the_call():
    game = ObstacleGame(dict.fromkeys((A, B, C, D), ("snow_bush", "")))
    result = game.flow().run(3)
    assert result.status is S.REJECTED and result.taps == ["obstacle"] * 3


def test_a_bar_that_appears_late_is_read():
    game = ObstacleGame({A: BUSH})
    held = {"left": 2}

    def before(g):
        if g.selected is not None and held["left"]:
            held["left"] -= 1
            g.screen = lambda: hidden(g)
        else:
            g.screen = None

    def hidden(g):
        selected, g.selected, g.screen, g.before_shot = g.selected, None, None, None
        frame = g.screenshot()
        g.selected, g.before_shot = selected, before
        return frame

    game.before_shot = before
    assert game.flow().run(1).status is S.REMOVED


def test_a_price_that_changes_right_before_remove_is_not_paid():
    game = ObstacleGame({A: BUSH})
    game.before_shot = after_select(lambda g: g.obstacles.update({A: MUSHROOM}), 3)
    result = game.flow().run(1)
    assert result.removed == [] and game.removes == 0 and game.selected is None


@pytest.mark.parametrize("free", [0, None])
def test_a_builder_gone_after_the_selection_means_no_remove(free):
    game = ObstacleGame({A: BUSH})
    game.before_shot = after_select(lambda g: setattr(g, "free", free), 3)
    result = game.flow().run(1)
    assert result.removed == [] and game.removes == 0 and game.selected is None


@pytest.mark.parametrize(("free", "elixir"), [(0, 6_500_000), (None, 6_500_000), (1, None)])
def test_no_input_without_a_builder_or_a_counter(free, elixir):
    game = ObstacleGame({A: BUSH}, free=free, elixir=elixir)
    result = game.flow().run(1)
    assert result.status is S.NOT_READY and game.actions == []


def test_over_price_and_empty_storage_are_not_paid():
    game = ObstacleGame({A: BUSH})
    assert game.flow(config(max_price=249)).run(1).removed == []
    game.elixir = 200
    assert game.flow().run(1).removed == []
    assert game.removes == 0 and game.selected is None


def test_dear_trees_do_not_keep_the_cheap_ones_from_being_removed():
    tree = ("snow_tree", "bar_tree")
    game = ObstacleGame({A: tree, B: tree, C: tree, D: ("snow_trunk_a", "bar_trunk")})
    result = game.flow(config(max_price=1000)).run(3)
    assert result.status is S.REMOVED and [r.title for r in result.removed] == ["trunk"]
    # One tree was looked at, not all three.
    assert result.taps.count("obstacle") <= 2 and game.selected is None


def test_a_popup_during_the_deselect_passes():
    game = ObstacleGame({A: BUSH})

    def before(g):
        # The bar is read (too dear), then a popup comes up over it.
        before.seen += g.selected is not None
        if before.seen == 3:
            g.screen = popup_frame

    before.seen = 0
    game.before_shot = before
    flow = game.flow(config(max_price=249))
    result = flow.run(1)
    assert result.status is S.SKIPPED and flow.selected and game.selected == A


def test_an_exactly_unpaid_remove_backs_off():
    game = ObstacleGame({A: BUSH}, on_remove="nothing")
    result = game.flow().run(1)
    assert result.status is S.REFUSED and game.removes == 1 and game.selected is None


def test_a_payment_that_is_not_the_price_is_unverified():
    game, saved = ObstacleGame({A: BUSH}, on_remove="half"), []
    result = game.flow(saved=saved).run(1)
    assert result.status is S.UNVERIFIED and result.removed == [] and game.removes == 1
    assert saved[-1][0] == "obstacles_unverified"


def test_an_obstacle_in_the_place_of_the_bar_is_removed_when_nothing_is_selected():
    low = Point(700, 590)
    game = ObstacleGame({low: BUSH})
    assert len(game.flow().run(3).removed) == 1 and game.taps[0] == low


def test_a_bar_that_opened_there_meanwhile_gets_no_tap():
    low = Point(700, 590)
    game = ObstacleGame({low: BUSH, B: BUSH})
    game.before_shot = at_shot(3, lambda g: setattr(g, "selected", B))
    game.flow().run(1)
    assert low not in game.taps[:1]


def test_a_builder_who_needs_longer_is_waited_for_without_a_tap():
    # Live on 23.12.: a tree of 7 500 stayed selected ("Cancel") for more than ten seconds.
    game = ObstacleGame({A: BUSH, B: BUSH}, on_remove="slow", work_s=25)
    result = game.flow().run(3)
    assert result.status is S.REMOVED and len(result.removed) == 2 and game.removes == 2
    # Even close to the longest wait (WORK_S).
    game = ObstacleGame({A: BUSH, B: BUSH}, on_remove="slow", work_s=85)
    assert len(game.flow().run(1).removed) == 1


def test_fewer_gems_are_a_danger():
    result = (game := ObstacleGame({A: BUSH, B: BUSH}, on_remove="gems")).flow().run(3)
    assert result.status is S.DANGER and "2554 to 2549" in result.reason and game.removes == 1


def test_more_gems_are_a_gift():
    def on_tap(game, _point):
        if game.selected is not None:
            game.gems += 6

    game = ObstacleGame({A: BUSH, B: BUSH}, on_tap=on_tap)
    assert len(game.flow().run(3).removed) == 2


def test_a_slow_builder_ends_the_call_after_one():
    game = ObstacleGame({A: BUSH, B: BUSH}, work_s=1000)
    result = game.flow().run(3)
    assert result.status is S.REMOVED and len(result.removed) == 1
    assert "builder" in result.reason
    assert 90 <= game.clock() < 120


def test_a_popup_after_the_tap_gets_no_input_and_stays_untidy():
    game = ObstacleGame({A: BUSH})
    game.before_shot = after_select(lambda g: setattr(g, "screen", popup_frame))
    flow = game.flow()
    result = flow.run(1)
    assert result.status is S.SKIPPED and len(game.actions) == 1 and flow.selected
    # Back at the village: the next flow takes the bar away.
    game.screen = game.before_shot = None
    assert game.flow().tidy() and game.selected is None


def test_an_unknown_screen_after_the_tap_is_stuck():
    game, saved = ObstacleGame({A: BUSH}), []
    game.before_shot = after_select(lambda g: setattr(g, "screen", upgrade_rig.unknown))
    result = game.flow(saved=saved).run(1)
    assert result.status is S.STUCK and len(game.actions) == 1
    assert saved[-1][0] == "obstacles_stuck"


def test_a_locked_session_escapes_and_leaves_the_flow_untidy():
    def locked(_game, _point):
        raise SessionLocked("locked")

    game = ObstacleGame({A: BUSH}, on_tap=locked)
    flow = game.flow()
    with pytest.raises(SessionLocked):
        flow.run(1)
    assert flow.selected and flow.taps == ("obstacle",)


def test_a_bar_left_open_is_only_deselected():
    game = ObstacleGame({A: BUSH}, selected=A)
    result = game.flow().run(3)
    assert result.status is S.NOT_READY and result.taps == ["deselect"]
    assert game.selected is None


def test_a_selection_that_stays_is_not_home():
    game = ObstacleGame({A: ("snow_bush", "bar_one_button")}, deselect_ignored=True)
    flow = game.flow()
    result = flow.run(1)
    assert result.status is S.NOT_HOME and flow.selected
    assert 1 <= result.taps.count("deselect") <= 5


def test_a_zoomed_village_is_zoomed_out_first():
    game = ObstacleGame({A: BUSH}, zoom=3)
    result = game.flow().run(1)
    assert result.status is S.REMOVED and result.taps[:4] == ["zoom"] * 4


def test_a_removal_the_log_cannot_keep_is_not_made(monkeypatch):
    memory = ObstacleLog(None)

    def refuse():
        raise OSError("disk full")

    monkeypatch.setattr(memory, "record_removal", refuse)
    game = ObstacleGame({A: BUSH})
    result = game.flow(memory=memory).run(1)
    assert result.status is S.REFUSED and game.removes == 0 and game.selected is None


def test_an_obstacle_that_vanishes_before_the_tap_is_not_tapped():
    game = ObstacleGame({A: BUSH})
    game.before_shot = at_shot(3, lambda g: g.obstacles.clear())
    result = game.flow().run(1)
    assert result.status is S.NOTHING and game.actions == []


def test_the_tree_above_the_map_is_removed_and_the_deselect_tap_stays_below():
    # Live 23.12.: at y 48 it was neither searched nor allowed to be tapped.
    game = ObstacleGame({Point(705, 48): ("new_tree", "bar_big_tree")})
    result = game.flow().run(3)
    assert [(i.kind, i.price) for i in result.removed] == [("tree", 10_000)]
    # The same place with another bar: refused, and grass is tapped on the map only.
    game = ObstacleGame({Point(705, 48): ("new_tree", "bar_clashmas_tree")})
    assert game.flow(config(remove_event_trees=True)).run(3).removed == []
    assert game.gold == 5_000_000 and game.selected is None
    assert len(game.taps) == 2 and game.taps[1].y >= 115
