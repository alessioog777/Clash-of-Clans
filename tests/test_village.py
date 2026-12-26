"""The village routine on scripted synthetic frames."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice, FakeGame
from supervisor_rig import events

from cocbot.errors import ScreenshotError
from cocbot.geometry import Point, Region
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.village import VillageRoutine, format_resources

GOLD_AT = Point(450, 260)
GOLD_2_AT = Point(560, 330)
ELIXIR_AT = Point(520, 400)
DARK_AT = Point(620, 280)
GOLD = ("pos_gold_a", GOLD_AT)
GOLD_WEAK = ("pos_gold_c", GOLD_2_AT)
ELIXIR = ("pos_elixir_b", ELIXIR_AT)
DARK = ("pos_dark_elixir_a", DARK_AT)
EMPTY = frames.village_frame(1)


@pytest.fixture(scope="module")
def layout():
    full = frames.shipped_layout()
    # A small safe region keeps the search fast; the rules stay the shipped ones.
    collect = replace(full.collect, safe_region=Region(400, 220, 300, 260), exclusions=())
    return replace(full, collect=collect)


@pytest.fixture(scope="module")
def classifier():
    return frames.shipped_classifier()


class Bench:
    """A routine, a scripted device and a state whose village is on screen since t = 0."""

    def __init__(self, window_config, layout, classifier, clock, after_tap=(EMPTY,), **changes):
        self.cfg = replace(window_config.village, **changes)
        self.clock = clock
        self.device = FakeDevice(list(after_tap), frames.SIZE)
        self.state = GameState()
        self.state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        self.classifier = classifier
        self.routine = VillageRoutine(self.cfg, layout, classifier, sleep=clock.sleep)

    def run(self, frame, now: float) -> None:
        self.clock.now = now
        context = TickContext(
            self.device,
            FakeGame(),
            self.state,
            frame,
            self.classifier.classify(frame),
            now,
        )
        self.routine.run(context)

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.device.actions if action[0] == "tap"]


@pytest.fixture
def bench(window_config, layout, classifier, clock):
    def build(**kwargs) -> Bench:
        return Bench(window_config, layout, classifier, clock, **kwargs)

    return build


def test_a_counter_needs_two_equal_reads(bench, supervisor_logs):
    b = bench(collect_enabled=False)
    b.run(EMPTY, 10.0)
    assert b.state.resources == Resources()
    assert b.state.resources_at is None
    assert events(supervisor_logs, "resources") == []
    b.run(frames.village_frame(2), 12.0)
    assert b.state.resources == Resources(**frames.DEFAULT_VALUES)
    assert b.state.resources_at == 12.0
    (record,) = events(supervisor_logs, "resources")
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        "event=resources gold=5374895 elixir=7967749 dark_elixir=183900 gems=2524"
    )
    b.run(EMPTY, 14.0)
    assert len(events(supervisor_logs, "resources")) == 1  # nothing changed: no new line
    assert b.state.resources_at == 12.0


def test_a_counter_that_is_counting_up_is_not_stored(bench, supervisor_logs):
    b = bench(collect_enabled=False)
    b.run(frames.village_frame(1, counters={"gold": "gold_1275991_1"}), 10.0)
    b.run(frames.village_frame(1, counters={"gold": "gold_2924895_1"}), 12.0)
    assert b.state.resources == Resources(elixir=7967749, dark_elixir=183900, gems=2524)
    assert "gold=unknown" in events(supervisor_logs, "resources")[0].getMessage()
    b.run(frames.village_frame(1, counters={"gold": "gold_2924895_2"}), 14.0)
    assert b.state.resources.gold == 2924895
    assert b.state.resources_at == 14.0
    # An unreadable frame in between does not confirm anything and keeps the old value.
    b.run(frames.village_frame(1, counters={"gold": None}), 16.0)
    b.run(frames.village_frame(1, counters={"gold": "gold_5374895_1"}), 18.0)
    assert b.state.resources.gold == 2924895
    b.run(frames.village_frame(1, counters={"gold": "gold_5374895_2"}), 20.0)
    assert b.state.resources.gold == 5374895


def test_a_pass_taps_one_bubble_per_kind_best_first(bench, supervisor_logs):
    start = frames.village_frame(1, bubbles=[GOLD_WEAK, ELIXIR, GOLD])
    after_gold = frames.village_frame(1, bubbles=[ELIXIR])
    b = bench(after_tap=[after_gold, EMPTY])
    b.run(start, 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT), frames.bubble_tap_point(ELIXIR_AT)]
    assert b.state.total_collect_taps == 2
    assert b.state.last_collect_at == 10.0
    assert b.clock.sleeps == [1.5, 1.5, 0.5]  # and one more look at the counters
    first, second = events(supervisor_logs, "collect_tap")
    assert first.getMessage() == "event=collect_tap kind=gold x=469 y=277 score=1.000"
    assert second.getMessage().startswith("event=collect_tap kind=elixir x=539 y=417 score=0.9")
    (done,) = events(supervisor_logs, "collect_pass")
    assert done.getMessage() == "event=collect_pass taps=2"
    assert events(supervisor_logs, "collect_no_effect") == []


def test_the_stock_is_read_again_after_collecting(bench, supervisor_logs):
    """The next job may cover the counters, and the window showed the old gold (26.12.)."""
    running = frames.village_frame(1, counters={"gold": "gold_1275991_1"})
    done = frames.village_frame(1, counters={"gold": "gold_2924895_1"})
    b = bench(
        after_tap=[running, done, frames.village_frame(1, counters={"gold": "gold_2924895_2"})]
    )
    b.run(frames.village_frame(1), 2.0)  # not settled: it is only read
    b.run(frames.village_frame(1, bubbles=[GOLD]), 10.0)
    assert b.state.resources.gold == 2924895
    assert b.clock.sleeps == [1.5, 0.5, 0.5]
    assert "gold=2924895" in events(supervisor_logs, "resources")[-1].getMessage()


def test_a_stock_that_keeps_running_ends_the_looks(bench):
    values = ["gold_1275991_1", "gold_2924895_1"] * 4
    b = bench(after_tap=[frames.village_frame(1, counters={"gold": name}) for name in values])
    b.run(frames.village_frame(1, bubbles=[GOLD]), 10.0)
    assert b.clock.sleeps == [1.5, 0.5, 0.5, 0.5, 0.5]
    assert b.state.resources.gold is None


def test_a_kind_is_tapped_once_even_if_its_other_bubble_stays(bench):
    # The weaker gold bubble is still there after the tap: it is not tapped in this pass.
    start = frames.village_frame(1, bubbles=[GOLD, GOLD_WEAK])
    b = bench(after_tap=[frames.village_frame(1, bubbles=[GOLD_WEAK])])
    b.run(start, 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]


def test_the_cap_limits_the_taps_of_a_pass(bench, supervisor_logs):
    start = frames.village_frame(1, bubbles=[GOLD, ELIXIR, DARK])
    b = bench(after_tap=[frames.village_frame(1, bubbles=[ELIXIR, DARK])], max_taps_per_pass=1)
    b.run(start, 10.0)
    assert len(b.taps) == 1
    assert events(supervisor_logs, "collect_pass")[0].getMessage() == "event=collect_pass taps=1"


def test_interval_and_settle_time_are_respected(bench):
    start = frames.village_frame(1, bubbles=[GOLD])
    b = bench()
    b.run(start, 2.9)  # the village is on screen for less than settle_s
    assert b.taps == []
    b.run(start, 3.0)
    assert len(b.taps) == 1
    b.run(start, 32.9)  # less than collect_interval_s after the last pass
    assert len(b.taps) == 1
    b.run(start, 33.0)
    assert len(b.taps) == 2


def test_a_pass_without_bubbles_taps_nothing_and_logs_nothing(bench, supervisor_logs):
    b = bench()
    b.run(EMPTY, 10.0)
    assert b.device.actions == []
    assert events(supervisor_logs, "collect_pass") == []


def test_another_screen_after_a_tap_aborts_the_pass(bench, supervisor_logs):
    start = frames.village_frame(1, bubbles=[GOLD, ELIXIR])
    b = bench(after_tap=[frames.dialog_frame(1, bubbles=[ELIXIR])])
    b.run(start, 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]
    (aborted,) = events(supervisor_logs, "collect_aborted")
    assert aborted.levelno == logging.WARNING
    assert aborted.getMessage() == "event=collect_aborted screen=disconnected"


def test_an_unknown_screen_after_a_tap_aborts_the_pass(bench, supervisor_logs):
    b = bench(after_tap=[frames.texture(4)])
    b.run(frames.village_frame(1, bubbles=[GOLD, ELIXIR]), 10.0)
    assert len(b.taps) == 1
    assert events(supervisor_logs, "collect_aborted")[0].getMessage().endswith("screen=unknown")


def test_a_bubble_that_stays_is_left_alone_for_the_backoff(bench, supervisor_logs):
    start = frames.village_frame(1, bubbles=[GOLD])
    b = bench(after_tap=[start])
    b.run(start, 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]
    (no_effect,) = events(supervisor_logs, "collect_no_effect")
    assert no_effect.getMessage() == "event=collect_no_effect kind=gold"
    b.run(start, 40.0)
    b.run(start, 570.0)
    assert len(b.taps) == 1
    # Another kind is not held back by it.
    b.run(frames.village_frame(1, bubbles=[GOLD, ELIXIR]), 600.0)
    assert b.taps[1:] == [frames.bubble_tap_point(ELIXIR_AT)]
    b.run(start, 640.0)  # 10 + no_effect_backoff_s is over
    assert b.taps[2:] == [frames.bubble_tap_point(GOLD_AT)]


def test_collect_disabled_never_taps(bench):
    b = bench(collect_enabled=False)
    for now in (10.0, 50.0, 900.0):
        b.run(frames.village_frame(1, bubbles=[GOLD, ELIXIR, DARK]), now)
    assert b.device.actions == []
    assert b.state.total_collect_taps == 0


def test_a_failing_screenshot_in_a_pass_causes_no_retry_before_the_interval(bench, supervisor_logs):
    start = frames.village_frame(1, bubbles=[GOLD])
    b = bench(after_tap=[ScreenshotError("no frame"), EMPTY])
    with pytest.raises(ScreenshotError):
        b.run(start, 10.0)
    assert len(b.taps) == 1
    assert events(supervisor_logs, "collect_pass")[0].getMessage() == "event=collect_pass taps=1"
    b.run(start, 12.0)
    b.run(start, 39.0)
    assert len(b.taps) == 1
    b.run(start, 40.0)
    assert len(b.taps) == 2


def test_format_resources():
    assert format_resources({"gold": 5, "elixir": None, "gems": 0}) == [
        "gold: 5",
        "elixir: unknown",
        "dark_elixir: unknown",
        "gems: 0",
    ]


def box_over(frame, region: Region):
    """``frame`` with a box of the dialogs' fill colour that no screen definition knows."""
    covered = frame.copy()
    covered[region.y : region.y + region.h, region.x : region.x + region.w] = frames.DIALOG_FILL
    return covered


# Narrower than the game's standard dialog and off-centre: the pad strips of the
# ``system_dialog`` definition stay village, so the classifier still says "village".
ODD_BOX = Region(450, 330, 200, 120)


def test_an_unrecognised_box_over_the_village_blocks_the_pass(bench, classifier, supervisor_logs):
    covered = box_over(frames.village_frame(1, bubbles=[GOLD, ELIXIR]), ODD_BOX)
    assert classifier.classify(covered).screen is Screen.VILLAGE
    b = bench()
    b.run(covered, 10.0)
    assert b.taps == []
    assert b.device.actions == []
    (blocked,) = events(supervisor_logs, "collect_blocked")
    assert blocked.levelno == logging.WARNING
    assert blocked.getMessage() == "event=collect_blocked reason=overlay"
    # The next pass is due after the normal interval, and taps once the box is gone.
    b.run(frames.village_frame(1, bubbles=[GOLD]), 20.0)
    assert b.taps == []
    b.run(frames.village_frame(1, bubbles=[GOLD]), 40.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]


def test_a_box_that_appears_during_a_pass_stops_it(bench, classifier, supervisor_logs):
    covered = box_over(frames.village_frame(1, bubbles=[ELIXIR]), ODD_BOX)
    assert classifier.classify(covered).screen is Screen.VILLAGE
    b = bench(after_tap=[covered])
    b.run(frames.village_frame(1, bubbles=[GOLD, ELIXIR]), 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]
    assert len(events(supervisor_logs, "collect_blocked")) == 1
    assert "taps=1" in events(supervisor_logs, "collect_pass")[0].getMessage()


def test_a_small_dark_patch_does_not_block(bench):
    speckled = box_over(frames.village_frame(1, bubbles=[GOLD]), Region(600, 420, 30, 30))
    b = bench()
    b.run(speckled, 10.0)
    assert b.taps == [frames.bubble_tap_point(GOLD_AT)]
