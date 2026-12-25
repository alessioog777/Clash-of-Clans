"""The quick look that spares most template searches (``likeness``) never changes a result."""

import cv2
import frames
import numpy as np
import pytest
from test_scaled_troop_bar import there_and_back

from cocbot import icon_search, scaled
from cocbot.counters import _similarities
from cocbot.likeness import MARGIN, rough_scores
from cocbot.troop_bar import read_troop_bar


def pictures(count: int, seed: int = 3) -> list[np.ndarray]:
    noise = np.random.default_rng(seed).integers(0, 256, (count, 12, 16, 3), np.uint8)
    return [cv2.GaussianBlur(image, (0, 0), 1.5) for image in noise]


def test_a_rough_score_is_that_of_the_usual_search():
    images = pictures(6)
    area = cv2.copyMakeBorder(images[2], 2, 3, 4, 1, cv2.BORDER_REFLECT)
    rough = rough_scores(area, images)
    usual = [cv2.matchTemplate(area, i, cv2.TM_CCOEFF_NORMED).max() for i in images]
    assert np.abs(rough - usual).max() < MARGIN / 4
    assert rough.argmax() == 2


def test_what_has_no_contrast_is_left_to_the_usual_search():
    images = pictures(2)
    area = cv2.copyMakeBorder(images[0], 2, 2, 20, 2, cv2.BORDER_CONSTANT, value=(90, 90, 90))
    assert np.isinf(rough_scores(area, images)).all()
    flat = np.full_like(images[0], 90)
    scores = rough_scores(images[0], [images[0], flat])
    assert np.isfinite(scores[0]) and np.isinf(scores[1])


def test_other_kinds_of_pictures_are_left_to_the_usual_search():
    grey = [image[:, :, 0] for image in pictures(2)]
    assert np.isinf(rough_scores(grey[0], grey)).all()


def everything(area, images):
    return np.full(len(images), np.inf)


@pytest.mark.parametrize("soft", (False, True))
def test_the_bar_is_read_as_if_every_icon_was_searched_for(monkeypatch, soft):
    layout = frames.shipped_troop_bar_layout()
    frame = frames.bar_frame(1)
    if soft:
        frame = there_and_back(frame)
    with scaled.reading_scaled(soft):
        quick = read_troop_bar(frame, layout)
        monkeypatch.setattr(icon_search, "rough_scores", everything)
        monkeypatch.setattr(scaled, "rough_scores", everything)
        assert read_troop_bar(frame, layout) == quick
    assert all(slot.unit for slot in quick.slots)


@pytest.mark.parametrize("soft", (False, True))
def test_few_icons_are_searched_for(monkeypatch, soft):
    layout = frames.shipped_troop_bar_layout()
    frame, searched = there_and_back(frames.bar_frame(1)), []
    real = icon_search.match_in_region

    def counting(*args):
        searched.append(args)
        return real(*args)

    monkeypatch.setattr(icon_search, "match_in_region", counting)
    with scaled.reading_scaled(soft):
        bar = read_troop_bar(frame, layout)
    assert len(searched) <= 2 * len(bar.slots)


def test_the_likeness_of_a_digit_is_exact():
    rng = np.random.default_rng(5)
    templates = rng.random((4, 36, 32), np.float32)
    for patch in (templates[1], rng.random((36, 32), np.float32), np.zeros((36, 32), np.float32)):
        wanted = [0.0] * len(templates)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                moved = np.roll(np.roll(patch, dy, 0), dx, 1).ravel()
                for number, template in enumerate(templates.reshape(4, -1)):
                    both = np.minimum(moved, template).sum(dtype=np.float64)
                    either = np.maximum(moved, template).sum(dtype=np.float64)
                    wanted[number] = max(wanted[number], both / either)
        assert _similarities(patch, templates).tolist() == wanted
