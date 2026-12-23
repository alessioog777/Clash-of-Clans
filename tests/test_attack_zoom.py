"""The proof that an enemy village is zoomed out: the view comparison that tolerates
animated parts of the map, the test turns that go on zooming out a village that arrived
zoomed in deeper than six notches, and the frames kept when the proof fails."""

import logging

import cv2
import frames
import numpy as np
import pytest
from attack_rig import VIEW, AttackSim, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_layout import MAX_ZOOM_TESTS, view_change, view_moved, view_signature
from cocbot.zoom_dump import SCALE, save_zoom_frames, zoom_dump_for

S = frames.SIZE


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def make(cfg, sim, clock, **kwargs) -> Attack:
    return Attack(
        cfg,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        **kwargs,
    )


def accept(_loot) -> bool:
    return True


def events(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={name}" in r.getMessage()]


def zoomed(frame: np.ndarray, factor: float) -> np.ndarray:
    matrix = cv2.getRotationMatrix2D((600, 330), 0, factor)
    return cv2.warpAffine(frame, matrix, (S.width, S.height))


# --- the comparison ----------------------------------------------------------------------


def test_an_animated_part_of_the_map_does_not_move_the_view():
    still = frames.texture(1)
    first = view_signature(still, S)
    animated = still.copy()
    # Nearly a third of the probe changes completely (fireworks, an event decoration).
    animated[60:340, 280:680] = 255 - animated[60:340, 280:680]
    after = view_signature(animated, S)
    assert float(np.abs(first - after).mean()) > 5.0  # the mean used before: "moved"
    assert view_moved(first, after) is False
    snow = still.copy()
    snow[np.random.default_rng(3).random(still.shape[:2]) < 0.03] = 255
    assert view_moved(first, view_signature(snow, S)) is False


@pytest.mark.parametrize("factor", [1.02, 1.1, 1 / 1.1])
def test_a_zoom_moves_the_view(factor):
    still = frames.texture(1)
    change = view_change(view_signature(still, S), view_signature(zoomed(still, factor), S))
    assert change is not None
    assert view_moved(view_signature(still, S), view_signature(zoomed(still, factor), S))


def test_an_unknown_view_has_no_change():
    assert view_change(None, view_signature(frames.texture(1), S)) is None


# --- the test turns ----------------------------------------------------------------------


def test_a_village_deeper_than_six_notches_is_zoomed_out_by_more_test_turns(cfg, sim, clock, logs):
    sim.zoom_needed = 8  # +1, -6 leave it two notches short; the third test turn rests
    dumped = []
    result = make(cfg, sim, clock, zoom_dump=dumped.append).run(0, accept)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert [w[2] for w in sim.wheels] == [1, -6, -2, -2, -2]
    assert events(logs, "attack_zoomed_out") == ["event=attack_zoomed_out tests=3"]
    assert len(events(logs, "attack_zoom_view")) == 5
    assert dumped == []


def test_a_view_that_never_stops_is_not_zoomed_out_and_its_frames_are_kept(cfg, sim, clock, logs):
    sim.zoom_needed = 100
    dumped = []
    result = make(cfg, sim, clock, zoom_dump=dumped.append).run(0, accept)
    assert result.status is AttackStatus.ABORTED and result.home and not result.committed
    assert "not known to be zoomed out" in result.reason and sim.map_taps == []
    assert [w[2] for w in sim.wheels] == [1, -6] + [-2] * MAX_ZOOM_TESTS
    (kept,) = dumped
    labels = [label for label, _ in kept]
    assert labels == ["start", "in1", "out6"] + [f"test{n}" for n in range(1, 6)]
    assert all(frame.shape == (S.height, S.width, 3) for _, frame in kept)
    assert events(logs, "attack_zoomed_out") == []


def test_slow_looks_do_not_end_the_wait_for_a_view_at_rest(cfg, sim, clock, monkeypatch):
    # Live 23.12.: with the machine at 99 % CPU only three looks fitted into zoom_settle_s.
    sim.zoom_anim_s = 2.5
    shot = sim.screenshot

    def slow():
        clock.sleep(1.3)
        return shot()

    monkeypatch.setattr(sim, "screenshot", slow)
    result = make(cfg, sim, clock).run(0, accept)
    assert "did not come to rest" not in (result.reason or "")
    assert result.committed


def test_a_view_that_does_not_rest_keeps_its_last_looks(cfg, sim, clock):
    sim.zoom_anim_s = 1000.0
    dumped = []
    result = make(cfg, sim, clock, zoom_dump=dumped.append).run(0, accept)
    assert "did not come to rest" in result.reason
    (kept,) = dumped
    assert [label for label, _ in kept] == ["start", "in1-moving0", "in1-moving1", "in1-moving2"]


def test_an_animated_village_is_still_proven_zoomed_out(cfg, sim, clock):
    # A blinking patch over a quarter of the probe: with the mean it never came to rest.
    shot = sim.screenshot
    looks = []

    def blinking():
        frame = shot()
        if sim.state != "scout":
            return frame
        looks.append(1)
        frame = frame.copy()
        patch = frames.texture(900 + len(looks) % 2)
        frame[VIEW.y : VIEW.y + 250, VIEW.x : VIEW.x + 300] = patch[:250, :300]
        return frame

    sim.screenshot = blinking
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert [w[2] for w in sim.wheels] == [1, -6, -2]


# --- the frames on disk ------------------------------------------------------------------


def test_the_frames_are_saved_at_half_size(tmp_path):
    from datetime import UTC, datetime

    kept = [("start", frames.texture(1)), ("test1", frames.texture(2))]
    paths = save_zoom_frames(kept, tmp_path, datetime(2026, 12, 19, 13, 0, tzinfo=UTC))
    assert [p.parent.name for p in paths] == ["20261219-130000"] * 2
    assert paths[0].name.endswith("_start_00001.png") and paths[1].name.endswith("_test1_00002.png")
    image = cv2.imread(str(paths[0]))
    assert image.shape == (int(S.height * SCALE), int(S.width * SCALE), 3)


def test_saving_never_raises(tmp_path, logs):
    from datetime import UTC, datetime

    blocker = tmp_path / "zoom"
    blocker.write_text("a file where the folder should be")
    assert save_zoom_frames([("start", frames.texture(1))], blocker, datetime.now(UTC)) == []
    assert len(events(logs, "attack_zoom_frames_failed")) == 1


def test_the_dump_saves_into_logs_zoom_a_bounded_number_of_times(tmp_path):
    dump = zoom_dump_for(tmp_path, max_per_run=2)
    dump([])
    for _ in range(3):
        dump([("start", frames.texture(1))])
    files = sorted((tmp_path / "zoom").rglob("*.png"))
    assert len(files) == 2
