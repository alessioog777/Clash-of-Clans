"""How often a row of a list is compared in a scaled picture (it took 10 s a page, 26.12.)."""

import numpy as np

from cocbot import scaled, scaled_lines
from cocbot import upgrade_menu_names as names


def _frame(value: int = 0) -> np.ndarray:
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[110:120, 880:900] = 200 + value
    return frame


def _reader(asked: list[int]):
    def read(frame: np.ndarray, top: int) -> tuple[float, str]:
        asked.append(top)
        return 0.9, "cannon"

    return read


def _line(frame: np.ndarray, asked: list[int], key: object = "test") -> object:
    return scaled_lines.read_line(
        frame, 100, 875, 1100, _reader(asked), lambda answer: answer, key=key
    )


def test_the_same_pixels_are_compared_once(monkeypatch):
    monkeypatch.setattr(scaled_lines, "_answers", type(scaled_lines._answers)())
    asked: list[int] = []
    with scaled.reading_scaled():
        assert _line(_frame(), asked) == (0.9, "cannon")
        once = len(asked)
        assert _line(_frame(), asked) == (0.9, "cannon")
        assert len(asked) == once
        # One other pixel value, another question or no key: it is compared again.
        _line(_frame(1), asked)
        _line(_frame(), asked, key="other")
        _line(_frame(), asked, key=None)
    assert len(asked) == 4 * once


def test_only_so_many_rows_are_remembered(monkeypatch):
    monkeypatch.setattr(scaled_lines, "_answers", type(scaled_lines._answers)())
    monkeypatch.setattr(scaled_lines, "KEPT", 2)
    with scaled.reading_scaled():
        for value in range(4):
            _line(_frame(value), [])
    assert len(scaled_lines._answers) == 2


def test_after_the_first_sizes_only_the_leaders_are_compared():
    leaders = names._Leaders()
    scores = {name: (index / 100, 0, 0) for index, name in enumerate(names.NAMES)}
    for _ in scaled_lines.COARSE:
        assert set(leaders.names()) == set(names.NAMES)
        leaders.note(scores)
    assert set(leaders.names()) == set(list(names.NAMES)[-names.LEADERS :])


def test_a_row_without_a_name_in_the_first_sizes_keeps_all_names():
    leaders = names._Leaders()
    leaders._looks = len(scaled_lines.COARSE)
    assert set(leaders.names()) == set(names.NAMES)
