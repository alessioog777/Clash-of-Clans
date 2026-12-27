"""A scaled picture is read with fewer searches (``likeness_far``) and with answers kept from
earlier frames (``answers``), and still read the same."""

import cv2
import frames
import numpy as np
import pytest
from test_scaled_troop_bar import there_and_back
from wide_game import SMALL, TAKEN, wide_picture

from cocbot import counters, icon_search, likeness_far, scaled, troop_cards
from cocbot.answers import Answers, Same
from cocbot.likeness_far import Look, usual_search
from cocbot.troop_bar import read_troop_bar
from cocbot.wide_view import WideEye

NAMES = ("scout1", "end_03", "bar_x6", "clouds", "back", "builder_menu", "attack_menu", "army")


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    monkeypatch.setattr(scaled, "_known", {})
    monkeypatch.setattr(counters, "_seen", Answers(3000))
    monkeypatch.setattr(troop_cards, "_counts", Answers(400))
    monkeypatch.setattr(icon_search, "_units", Answers(200))


def picture(height: int, width: int, seed: int, soft: float = 1.5) -> np.ndarray:
    noise = np.random.default_rng(seed).integers(0, 256, (height, width, 3), np.uint8)
    return cv2.GaussianBlur(noise, (0, 0), soft)


@pytest.mark.parametrize("light", (1.0, 0.1, 0.02))
def test_the_limit_is_never_below_the_usual_score_and_close_to_it(light):
    area = picture(70, 190, 1)
    area[:, 100:] = 0
    area[:, 100:] = cv2.convertScaleAbs(picture(70, 90, 2), alpha=light)
    for seed, (height, width) in enumerate(((12, 40), (30, 30), (50, 99), (70, 190)), 5):
        look = Look(area)
        for image in (picture(height, width, seed), area[:height, :width].copy()):
            score, x, y = usual_search(area, image)
            most, places = look.peak(image)
            assert score <= most <= score + 0.05
            if places is not None:
                assert places.x <= x < places.x + places.w
                assert places.y <= y < places.y + places.h


def test_black_places_have_no_score():
    area = np.zeros((60, 200, 3), np.uint8)
    area[:, :50] = picture(60, 50, 1)
    image = picture(20, 20, 9)
    assert usual_search(area, image)[0] <= Look(area).most(image) < 0.9
    assert Look(area[:, 60:]).most(image) == 0.0


def test_a_picture_without_contrast_or_too_large_is_told_apart():
    area = picture(40, 60, 1)
    assert Look(area).most(np.full((10, 20, 3), 90, np.uint8)) == float("inf")
    assert Look(area).most(picture(41, 20, 2)) == -1.0


def test_the_least_difference_is_never_above_the_real_one():
    area, image = picture(60, 90, 1), picture(20, 30, 2)
    image[:] = cv2.convertScaleAbs(image, alpha=0.5)
    look = Look(area)
    differences = [
        cv2.absdiff(area[y : y + 20, x : x + 30], image).mean()
        for y in range(41)
        for x in range(61)
    ]
    assert 20 < look.least_difference(image) <= min(differences)
    assert look.least_difference(area[7:27, 5:35]) == 0.0


def test_a_moved_icon_keeps_its_mean_colour():
    # ``scaled.Look.differs`` allows this much between an icon and its moved copies.
    for definition in frames.shipped_classifier()._definitions:
        for anchor in definition.anchors:
            for template in (anchor.template, *anchor.alternatives) if anchor.template else ():
                image = template.image
                if not scaled.is_text(image):
                    apart = [
                        np.abs(copy.mean(axis=(0, 1)) - image.mean(axis=(0, 1))).mean()
                        for copy in scaled._parts_of(image)
                    ]
                    assert max(apart) < scaled._COPIES_APART, anchor.name


def test_only_so_much_is_kept(monkeypatch):
    monkeypatch.setattr(likeness_far, "_spectra", type(likeness_far._spectra)())
    monkeypatch.setattr(likeness_far, "_KEPT_BYTES", 200_000)
    look = Look(picture(40, 60, 1))
    images = [picture(10, 20, seed) for seed in range(30)]
    first = [look.most(image) for image in images]
    assert 1 <= len(likeness_far._spectra) < 30
    assert [look.most(image) for image in images] == first


@pytest.mark.parametrize("size", (TAKEN, SMALL))
@pytest.mark.parametrize("name", NAMES)
def test_a_screen_is_told_as_if_every_anchor_was_scored(name, size):
    classifier, frame = frames.shipped_classifier(), WideEye().look(wide_picture(name, size))[0]
    with scaled.reading_wide():
        quick = classifier.classify(frame)
        scaled._known.clear()
        full = classifier.classify(frame, every=True)
        assert (quick.screen, quick.score, quick.tap) == (full.screen, full.score, full.tap)
        assert len(full.details) == len(classifier._definitions)
        matched = {detail.screen for detail in full.details if detail.matched}
        for detail in full.details:
            scaled._known.clear()
            assert classifier.shows(frame, {detail.screen}) is (detail.screen in matched)


def test_a_bar_that_changes_or_moves_is_read_anew():
    layout = frames.shipped_troop_bar_layout()
    first = frames.bar_frame(1)
    moved = frames.bar_frame(1, [(frames.troop_card(unit), x + 7) for unit, x in frames.ARMY])
    fewer = frames.bar_frame(1, [(frames.troop_card(unit), x) for unit, x in frames.ARMY[1:]])
    pictures = [there_and_back(frame) for frame in (first, moved, fewer)]

    def alone(frame):
        troop_cards._counts, icon_search._units = Answers(400), Answers(200)
        counters._seen = Answers(3000)
        return read_troop_bar(frame, layout)

    with scaled.reading_scaled():
        wanted = [alone(frame) for frame in pictures]
        for _ in range(2):
            assert [read_troop_bar(frame, layout) for frame in pictures] == wanted
    assert wanted[0] != wanted[1] != wanted[2]


def test_a_bar_that_stays_is_not_read_twice(monkeypatch):
    layout, frame = frames.shipped_troop_bar_layout(), there_and_back(frames.bar_frame(1))
    with scaled.reading_scaled():
        bar = read_troop_bar(frame, layout)

        def refuse(*_args, **_kwargs):
            raise AssertionError("this card was read before")

        monkeypatch.setattr(troop_cards, "read_count", refuse)
        monkeypatch.setattr(icon_search, "may_match", refuse)
        assert read_troop_bar(frame, layout) == bar
    # An exact picture never asks what a scaled one said.
    with pytest.raises(AssertionError):
        read_troop_bar(frames.bar_frame(1), layout)


def test_answers_are_kept_by_all_of_the_key_and_only_so_many():
    answers, asked = Answers(2), []

    def ask(key):
        return answers.of(key, lambda: asked.append(key))

    one, other = {}, {}
    for key in ((Same(one), 1), (Same(one), 1), (Same(other), 1), (Same(one), 1), 3, 4):
        ask(key)
    assert len(asked) == 4
    ask((Same(one), 1))
    assert len(asked) == 5


def test_an_error_is_no_answer():
    answers = Answers(2)
    with pytest.raises(ZeroDivisionError):
        answers.of("key", lambda: 1 / 0)
    assert answers.of("key", lambda: 7) == 7
