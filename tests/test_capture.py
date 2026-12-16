"""``cocbot capture``: fixed cadence, unique names, nothing overwritten."""

import threading
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from fakes import FakeClock, make_frame

from cocbot import capture_cli
from cocbot.capture_cli import MAX_PENDING_WRITES, capture_frames
from cocbot.errors import DeviceNotFound, InputError, ScreenshotError
from cocbot.geometry import Size
from cocbot.screencap import decode_frame, save_png

SIZE = Size(64, 40)
NOW = datetime(2026, 12, 16, 17, 0, 0, tzinfo=UTC)


class TimedDevice:
    """Takes ``shot_s`` seconds of fake time per screenshot; ``fail`` maps shot -> error."""

    def __init__(self, clock: FakeClock, shot_s, fail=None) -> None:
        self.clock = clock
        self.shot_s = shot_s
        self.fail = fail or {}
        self.taken_at: list[float] = []
        self.frames: list[np.ndarray] = []

    def screenshot(self):
        number = len(self.taken_at) + 1
        self.taken_at.append(self.clock())
        duration = self.shot_s(number) if callable(self.shot_s) else self.shot_s
        self.clock.advance(duration)
        if number in self.fail:
            raise self.fail[number]
        frame = make_frame(SIZE, seed=number)
        self.frames.append(frame)
        return frame


def run(tmp_path, device, clock, *, interval=0.33, count=5, now=lambda: NOW):
    return capture_frames(
        device,
        tmp_path,
        "cap",
        interval=interval,
        count=count,
        sleep=clock.sleep,
        clock=clock,
        now=now,
    )


def printed_paths(capsys) -> list[Path]:
    return [Path(line) for line in capsys.readouterr().out.splitlines()]


def test_shots_follow_a_fixed_cadence_whatever_the_screenshot_takes(tmp_path, capsys):
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.2)
    assert run(tmp_path, device, clock, interval=0.33, count=6) == 6
    assert device.taken_at == pytest.approx([0.0, 0.33, 0.66, 0.99, 1.32, 1.65])
    # The sleep is the interval minus the time the screenshot took; none after the last.
    assert clock.sleeps == pytest.approx([0.13] * 5)
    assert len(printed_paths(capsys)) == 6


def test_a_late_shot_is_taken_at_once_and_causes_no_burst(tmp_path, capsys):
    clock = FakeClock()
    durations = {2: 1.0}  # shot 2 takes three intervals
    device = TimedDevice(clock, shot_s=lambda n: durations.get(n, 0.1))
    assert run(tmp_path, device, clock, interval=0.33, count=5) == 5
    # Shot 3 follows the slow shot 2 at once; after it the cadence resumes from there.
    assert device.taken_at == pytest.approx([0.0, 0.33, 1.33, 1.66, 1.99])
    assert all(seconds > 0 for seconds in clock.sleeps)


def test_names_are_unique_and_in_order_even_within_one_millisecond(tmp_path, capsys):
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.0)
    assert run(tmp_path, device, clock, count=12) == 12
    paths = printed_paths(capsys)
    assert [path.name for path in paths] == [
        f"20261216-170000-000_cap_{number:05d}.png" for number in range(1, 13)
    ]
    assert sorted(tmp_path.iterdir()) == paths
    for path, frame in zip(paths, device.frames, strict=True):
        assert np.array_equal(decode_frame(path.read_bytes(), SIZE), frame)


def test_the_name_carries_the_time_of_the_shot(tmp_path, capsys):
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.1)
    stamps = iter([NOW.replace(microsecond=0), NOW.replace(microsecond=330_000)])
    assert run(tmp_path, device, clock, count=2, now=lambda: next(stamps)) == 2
    assert [path.name for path in printed_paths(capsys)] == [
        "20261216-170000-000_cap_00001.png",
        "20261216-170000-330_cap_00002.png",
    ]


def test_an_existing_file_is_never_overwritten(tmp_path, capsys):
    taken = tmp_path / "20261216-170000-000_cap_00002.png"
    taken.write_bytes(b"older frame")
    clock = FakeClock()
    assert run(tmp_path, TimedDevice(clock, shot_s=0.0), clock, count=3) == 3
    names = [path.name for path in printed_paths(capsys)]
    assert names[1] == "20261216-170000-000_cap_00002_2.png"
    assert taken.read_bytes() == b"older frame"
    assert len(list(tmp_path.iterdir())) == 4


def test_a_skipped_shot_keeps_its_number_free_and_the_cadence(tmp_path, capsys):
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.1, fail={2: ScreenshotError("blank frame")})
    assert run(tmp_path, device, clock, count=3) == 2
    assert device.taken_at == pytest.approx([0.0, 0.33, 0.66])
    assert [path.name[-9:-4] for path in printed_paths(capsys)] == ["00001", "00003"]


def test_a_device_error_aborts_without_waiting_for_the_remaining_shots(tmp_path):
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.1, fail={3: DeviceNotFound("gone")})
    with pytest.raises(DeviceNotFound):
        run(tmp_path, device, clock, count=10)
    assert len(device.taken_at) == 3


def test_a_write_error_is_an_input_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_bytes(b"")
    clock = FakeClock()
    with pytest.raises(InputError, match="cannot write screenshot"):
        run(blocker, TimedDevice(clock, shot_s=0.0), clock, count=2)


def gated_save(monkeypatch, gate: threading.Event) -> None:
    def slow_save(*args, **kwargs):
        gate.wait(timeout=10)
        return save_png(*args, **kwargs)

    monkeypatch.setattr(capture_cli, "save_png", slow_save)


@pytest.mark.parametrize("stop", ["device_error", "interrupt"])
def test_frames_queued_when_the_capture_stops_are_still_written(
    tmp_path, monkeypatch, capsys, stop
):
    """Ctrl+C or a device error must not drop the frames already taken but not written."""
    gate = threading.Event()
    gated_save(monkeypatch, gate)
    clock = FakeClock()
    if stop == "device_error":
        device = TimedDevice(clock, shot_s=0.0, fail={4: DeviceNotFound("gone")})
        expected = DeviceNotFound
        sleep = clock.sleep
    else:
        device = TimedDevice(clock, shot_s=0.0)
        expected = KeyboardInterrupt

        def sleep(seconds):
            if len(device.taken_at) == 3:
                raise KeyboardInterrupt
            clock.sleep(seconds)

    timer = threading.Timer(0.2, gate.set)
    timer.start()
    try:
        with pytest.raises(expected):
            capture_frames(
                device,
                tmp_path,
                "cap",
                interval=0.33,
                count=10,
                sleep=sleep,
                clock=clock,
                now=lambda: NOW,
            )
    finally:
        timer.cancel()
        gate.set()
    # All three frames were still queued when the capture stopped.
    paths = printed_paths(capsys)
    assert [path.name[-9:-4] for path in paths] == ["00001", "00002", "00003"]
    assert sorted(tmp_path.iterdir()) == paths


def test_a_queued_write_error_after_a_stop_does_not_hide_the_stop(tmp_path, monkeypatch):
    gate = threading.Event()

    def failing_save(*args, **kwargs):
        gate.wait(timeout=10)
        raise OSError("disk full")

    monkeypatch.setattr(capture_cli, "save_png", failing_save)
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.0)

    def sleep(seconds):
        gate.set()
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        capture_frames(
            device,
            tmp_path,
            "cap",
            interval=0.33,
            count=5,
            sleep=sleep,
            clock=clock,
            now=lambda: NOW,
        )
    assert list(tmp_path.iterdir()) == []


def test_the_capture_waits_when_the_writer_falls_behind(tmp_path, monkeypatch, capsys):
    """At most MAX_PENDING_WRITES frames wait for the writer thread, then the capture waits."""
    gate = threading.Event()
    written: list[int] = []

    def slow_save(*args, **kwargs):
        gate.wait(timeout=10)
        path = save_png(*args, **kwargs)
        written.append(1)
        return path

    monkeypatch.setattr(capture_cli, "save_png", slow_save)
    clock = FakeClock()
    device = TimedDevice(clock, shot_s=0.0)
    written_before_shot: list[int] = []
    take = device.screenshot

    def screenshot():
        written_before_shot.append(len(written))
        return take()

    device.screenshot = screenshot
    count = MAX_PENDING_WRITES + 3
    timer = threading.Timer(0.2, gate.set)
    timer.start()
    try:
        assert run(tmp_path, device, clock, count=count) == count
    finally:
        timer.cancel()
        gate.set()
    # Shots 1..MAX+1 go out while nothing is written; shot MAX+2 waits for the first write.
    assert written_before_shot[: MAX_PENDING_WRITES + 1] == [0] * (MAX_PENDING_WRITES + 1)
    assert written_before_shot[MAX_PENDING_WRITES + 1] >= 1
    assert len(printed_paths(capsys)) == count
