"""The zoom-out of the village when a needed HUD counter cannot be read."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest
from fakes import FakeDevice, FakeGame
from supervisor_rig import events

from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice, needed_counters
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.village import VillageRoutine, read_resources

HUD_DIR = frames.DATA_DIR / "hud"
# Where the committed HUD crops were cut out of their 1200x750 frames.
HUD_CROP_AT = Point(1000, 0)
READABLE = frames.village_frame(1)
NO_DARK = frames.village_frame(1, counters={"dark_elixir": None, "gems": None})
WHEEL = ("wheel", Point(600, 330), -10)
NEEDED = ("gold", "elixir", "dark_elixir")


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_layout()


@pytest.fixture(scope="module")
def classifier():
    return frames.shipped_classifier()


class Bench:
    """A routine that needs ``needed`` and a state whose village is on screen since t = 0."""

    def __init__(self, config, layout, classifier, clock, device_frames, needed, dry):
        self.cfg = replace(config.village, collect_enabled=False)
        self.clock = clock
        self.fake = FakeDevice(list(device_frames), frames.SIZE)
        self.device = DryRunDevice(self.fake) if dry else self.fake
        self.state = GameState()
        self.state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        self.classifier = classifier
        self.routine = VillageRoutine(
            self.cfg, layout, classifier, sleep=clock.sleep, needed=needed
        )

    def run(self, frame, now: float) -> None:
        self.clock.now = now
        classification = self.classifier.classify(frame)
        ctx = TickContext(self.device, FakeGame(), self.state, frame, classification, now)
        self.routine.run(ctx)

    @property
    def wheels(self) -> list[tuple]:
        return [action for action in self.fake.actions if action[0] == "wheel"]

    @property
    def shots(self) -> int:
        return sum(1 for action in self.fake.actions if action[0] == "screenshot")


@pytest.fixture
def bench(window_config, layout, classifier, clock):
    def build(device_frames=(READABLE,), needed=NEEDED, dry=False) -> Bench:
        return Bench(window_config, layout, classifier, clock, device_frames, needed, dry)

    return build


def test_an_unreadable_needed_counter_zooms_out_once_and_reads_again(bench, supervisor_logs):
    b = bench(device_frames=[NO_DARK, READABLE])
    b.run(NO_DARK, 10.0)
    assert b.wheels == [WHEEL]
    assert b.shots == 2  # frame B before the turn, the fresh frame after it
    assert b.clock.sleeps == [b.cfg.after_tap_s]
    (record,) = events(supervisor_logs, "hud_zoom_out")
    assert record.getMessage() == (
        "event=hud_zoom_out reason=unreadable:dark_elixir x=600 y=330 notches=-10"
    )
    # The fresh frame was read: one more equal read confirms every counter.
    b.run(READABLE, 12.0)
    assert b.state.resources == Resources(**frames.DEFAULT_VALUES)
    assert b.wheels == [WHEEL]


def test_readable_counters_turn_no_wheel(bench, supervisor_logs):
    b = bench()
    for now in (10.0, 100.0, 200.0):
        b.run(READABLE, now)
    assert b.wheels == [] and b.shots == 0
    assert events(supervisor_logs, "hud_zoom_out") == []


def test_an_unneeded_counter_turns_no_wheel(bench):
    b = bench()
    b.run(frames.village_frame(1, counters={"gems": None}), 10.0)
    assert b.wheels == []
    b = bench(needed=())
    b.run(NO_DARK, 10.0)
    assert b.wheels == []


def test_the_wheel_turns_at_most_once_per_interval(bench):
    b = bench(device_frames=[NO_DARK])
    b.run(NO_DARK, 10.0)
    b.run(NO_DARK, 12.0)
    b.run(NO_DARK, 10.0 + b.cfg.hud_zoom_interval_s - 1)
    assert b.wheels == [WHEEL]
    b.run(NO_DARK, 10.0 + b.cfg.hud_zoom_interval_s)
    assert b.wheels == [WHEEL, WHEEL]


def test_an_interval_of_zero_never_turns_the_wheel(bench, window_config, layout, classifier):
    b = bench(device_frames=[NO_DARK])
    b.routine = VillageRoutine(
        replace(b.cfg, hud_zoom_interval_s=0),
        layout,
        classifier,
        sleep=b.clock.sleep,
        needed=NEEDED,
    )
    b.run(NO_DARK, 10.0)
    assert b.wheels == [] and b.shots == 0


def test_no_wheel_while_the_village_settles(bench):
    b = bench(device_frames=[NO_DARK])
    b.run(NO_DARK, b.cfg.settle_s - 0.5)
    assert b.wheels == [] and b.shots == 0


def test_no_wheel_on_other_screens(bench):
    b = bench(device_frames=[NO_DARK])
    b.run(frames.loading_frame(1), 10.0)
    b.run(frames.dialog_frame(1, counters={"dark_elixir": None}), 20.0)
    assert b.wheels == [] and b.shots == 0


def test_no_wheel_when_frame_b_is_not_the_plain_village(bench, supervisor_logs):
    b = bench(device_frames=[frames.dialog_frame(1)])
    b.run(NO_DARK, 10.0)
    assert b.wheels == []
    (record,) = events(supervisor_logs, "hud_zoom_withheld")
    assert 'why="the screen is disconnected"' in record.getMessage()
    b.run(NO_DARK, 12.0)  # the try counts for the interval
    assert b.shots == 1


def test_no_wheel_on_a_dimmed_frame(bench):
    b = bench(device_frames=[NO_DARK])
    dimmed = frames.village_frame(1, counters={"dark_elixir": None}, dim=0.6)
    b.run(dimmed, 10.0)
    assert b.wheels == [] and b.shots == 0


def test_a_dry_run_sends_nothing(bench, supervisor_logs):
    b = bench(device_frames=[NO_DARK], dry=True)
    b.run(NO_DARK, 10.0)
    assert b.wheels == []
    assert [action[0] for action in b.fake.actions] == ["screenshot"]
    (record,) = events(supervisor_logs, "hud_would_zoom_out")
    assert "reason=unreadable:dark_elixir" in record.getMessage()
    assert events(supervisor_logs, "hud_zoom_out") == []


def test_a_screen_other_than_the_village_after_the_turn_skips_the_read(bench, supervisor_logs):
    b = bench(device_frames=[NO_DARK, frames.loading_frame(1)])
    b.run(NO_DARK, 10.0)
    assert b.wheels == [WHEEL]
    assert len(events(supervisor_logs, "hud_zoom_left")) == 1


def test_needed_counters(window_config):
    farm = replace(window_config.farm, gold_capacity=0, elixir_capacity=5, dark_elixir_capacity=5)
    config = replace(window_config, farm=farm)
    assert needed_counters(config, farm=False, upgrade=False) == ()
    assert needed_counters(config, farm=True, upgrade=False) == ("elixir", "dark_elixir")
    assert needed_counters(config, farm=False, upgrade=True) == ("gold",)
    assert needed_counters(config, farm=True, upgrade=True) == ("gold", "elixir", "dark_elixir")


def _hud_frame(name: str) -> np.ndarray:
    crop = cv2.imread(str(HUD_DIR / f"{name}.png"))
    frame = np.zeros((frames.SIZE.height, frames.SIZE.width, 3), np.uint8)
    h, w = crop.shape[:2]
    frame[HUD_CROP_AT.y : HUD_CROP_AT.y + h, HUD_CROP_AT.x : HUD_CROP_AT.x + w] = crop
    return frame


def test_live_hud_zoomed_in_is_unreadable_and_zoomed_out_readable(layout):
    """Live 2026-12-18: zoomed in, bright scenery behind the semi-transparent bars hides
    the dark elixir and gem digits; zoomed out every counter reads."""
    zoomed_in = read_resources(_hud_frame("zoomed_in"), layout.counters)
    assert zoomed_in == {"gold": 13020000, "elixir": 13230000, "dark_elixir": None, "gems": None}
    zoomed_out = read_resources(_hud_frame("zoomed_out"), layout.counters)
    assert zoomed_out == {"gold": 13020000, "elixir": 13230000, "dark_elixir": 193000, "gems": 2524}
