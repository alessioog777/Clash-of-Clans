"""The debug dump of unknown screens (captures/unknown)."""

from pathlib import Path

import numpy as np
import pytest
from supervisor_rig import Rig

from cocbot.state import Screen
from cocbot.unknown_dump import SUBDIR, UnknownDump, unknown_dump_for


def frame(value: int = 0) -> np.ndarray:
    image = np.zeros((750, 1200, 3), np.uint8)
    image[0, 0] = (value % 256, value // 256, 1)
    return image


class Saver:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, str]] = []

    def __call__(self, image, directory: Path, label: str) -> Path:
        self.calls.append((directory, label))
        return directory / f"{len(self.calls)}_{label}.png"


def dump(**limits) -> tuple[UnknownDump, Saver]:
    saver = Saver()
    return UnknownDump(Path("cap") / SUBDIR, save=saver, **limits), saver


def test_a_settled_unknown_screen_is_saved_once_per_stretch():
    d, saver = dump(settle_s=2.0, quiet_s=0.0)
    assert d.observe(frame(1), Screen.UNKNOWN, 0.0) is None  # not settled yet
    assert d.observe(frame(2), Screen.UNKNOWN, 2.0) == Path("cap/unknown/1_unknown_unknown.png")
    assert d.observe(frame(3), Screen.UNKNOWN, 10.0) is None  # same stretch
    assert saver.calls == [(Path("cap/unknown"), "unknown_unknown")]


def test_a_short_fade_between_known_screens_is_not_saved():
    d, saver = dump(settle_s=2.0, quiet_s=0.0)
    d.observe(frame(1), Screen.VILLAGE, 0.0)
    d.observe(frame(2), Screen.UNKNOWN, 1.0)
    d.observe(frame(3), Screen.VILLAGE, 2.5)
    d.observe(frame(4), Screen.UNKNOWN, 3.0)
    assert saver.calls == []


def test_known_screens_are_never_saved():
    d, saver = dump(settle_s=0.0, quiet_s=0.0)
    for t, screen in enumerate((Screen.VILLAGE, Screen.BATTLE, Screen.SCOUT, Screen.POPUP)):
        d.observe(frame(t), screen, float(t))
    assert saver.calls == []


def test_a_generic_dialog_is_saved_with_its_screen_in_the_name():
    d, saver = dump(settle_s=0.0, quiet_s=0.0)
    d.observe(frame(1), Screen.SYSTEM_DIALOG, 0.0)
    assert saver.calls == [(Path("cap/unknown"), "unknown_system_dialog")]


def test_saving_is_rate_limited_and_capped_per_run():
    d, saver = dump(settle_s=0.0, quiet_s=60.0, max_per_run=2)
    times = [0.0, 30.0, 61.0, 200.0, 400.0]
    for i, t in enumerate(times):
        d.observe(frame(i), Screen.UNKNOWN, t)
        d.observe(frame(100 + i), Screen.VILLAGE, t + 1)
    # 30 s is inside the quiet time; after the second file the cap holds.
    assert len(saver.calls) == 2
    assert len(d.saved) == 2


def test_the_same_frame_is_not_saved_twice():
    d, saver = dump(settle_s=0.0, quiet_s=0.0)
    d.observe(frame(7), Screen.UNKNOWN, 0.0)
    d.observe(frame(1), Screen.VILLAGE, 1.0)
    d.observe(frame(7), Screen.UNKNOWN, 2.0)
    assert len(saver.calls) == 1


def test_a_failing_save_costs_a_warning_not_the_run(caplog):
    def broken(image, directory, label):
        raise OSError("disk full")

    d = UnknownDump(Path("x"), settle_s=0.0, quiet_s=0.0, save=broken)
    assert d.observe(frame(1), Screen.UNKNOWN, 0.0) is None
    assert "unknown_dump_failed" in caplog.text
    assert d.saved == []


def test_negative_limits_are_refused():
    with pytest.raises(ValueError):
        UnknownDump(Path("x"), max_per_run=-1)


def test_the_live_dump_writes_png_files_below_the_capture_dir(tmp_path):
    d = unknown_dump_for(tmp_path)
    d.settle_s = 0.0
    path = d.observe(frame(5), Screen.UNKNOWN, 0.0)
    assert path is not None and path.parent == tmp_path / "unknown"
    assert path.read_bytes().startswith(b"\x89PNG")


def test_the_supervisor_hands_every_classified_frame_to_the_dump(config, clock):
    # Without definitions every frame is unknown; ticks are 2 s apart.
    d, saver = dump(settle_s=2.0, quiet_s=60.0)
    rig = Rig(config, clock, unknown_dump=d)
    rig.supervisor.startup()
    rig.ticks(3)
    assert saver.calls == [(Path("cap/unknown"), "unknown_unknown")]
