"""The name whitelist of the builder menu: every mask against every other, prefixes, and
the rules that keep a name from being guessed."""

import menu_rig as rig
import numpy as np
import pytest

from cocbot import upgrade_menu_names as names
from cocbot.upgrade_menu_layout import NAME_ANCHOR, NAME_BAND, NEW_NAME_ANCHOR
from cocbot.upgrade_menu_names import NAMES, match_name, name_mask

TOP = 200


def _line(mask: np.ndarray, x: int = NAME_ANCHOR) -> np.ndarray:
    """A frame with ``mask`` as white letters on the name line of a row at TOP."""
    frame = np.full((750, 1200, 3), 40, np.uint8)
    height, width = mask.shape
    y = TOP + NAME_BAND[0]
    frame[y : y + height, x : x + width][mask > 0] = 255
    return frame


def _cuts(mask: np.ndarray) -> list[int]:
    """The widths at which ``mask`` can be cut between two letters."""
    columns = mask.any(axis=0)
    return [x for x in range(1, mask.shape[1] - 1) if columns[x - 1] and not columns[x]]


@pytest.mark.parametrize("name_id", NAMES)
def test_every_name_reads_as_itself(name_id):
    found = match_name(_line(name_mask(name_id)), TOP, NAME_ANCHOR)
    assert (found.name_id, found.count) == (name_id, 1)
    assert found.score == pytest.approx(1.0)


def test_no_mask_scores_near_another_name():
    # The confusion matrix: each name drawn, every other mask scored on it. The closest
    # pair is the two "Bogenschützen..." (0.80), below MIN_SCORE.
    worst = 0.0
    for name_id in NAMES:
        band = names._band(_line(name_mask(name_id)), TOP)
        first = int(np.argmax(band[names.SHIFT : -names.SHIFT].any(axis=0)))
        scores = names.mask_scores(band, first)
        assert max(scores, key=lambda other: scores[other][0]) == name_id
        worst = max([worst, *(scores[other][0] for other in NAMES if other != name_id)])
    assert worst < names.MIN_SCORE
    assert worst > 0.75  # the margin to it is known, not luck


@pytest.mark.parametrize("name_id", NAMES)
def test_a_name_cut_between_any_two_letters_is_no_name(name_id):
    # "Bogenschützen" alone must not read as the tower or the queen, "Luft" not as
    # "Luftbombe": a prefix of a whitelisted name is never accepted.
    mask = name_mask(name_id)
    for width in _cuts(mask):
        assert match_name(_line(mask[:, :width]), TOP, NAME_ANCHOR).name_id is None, width


def test_the_end_rule_refuses_a_prefix_that_the_score_would_take():
    mask = name_mask("bogenschuetzenturm")
    found = match_name(_line(mask[:, :160]), TOP, NAME_ANCHOR)
    assert found.score >= names.MIN_SCORE
    assert (found.name_id, found.reason) == (None, "bogenschuetzenturm does not end there")


def test_a_name_with_more_letters_after_it_is_no_name():
    # "Bombe" followed by more text that is not "x N".
    mask = name_mask("bombe")
    tail = name_mask("mauer")
    gap = np.zeros((mask.shape[0], 8), np.float32)
    found = match_name(_line(np.hstack([mask, gap, tail])), TOP, NAME_ANCHOR)
    assert (found.name_id, found.reason) == (None, "text after bombe")


def test_a_name_that_starts_elsewhere_is_no_name():
    found = match_name(_line(name_mask("kanone"), x=NAME_ANCHOR + 12), TOP, NAME_ANCHOR)
    assert found.name_id is None
    assert found.reason.startswith("text starts at x")


def test_an_empty_name_line_is_no_name():
    found = match_name(np.full((750, 1200, 3), 40, np.uint8), TOP, NAME_ANCHOR)
    assert (found.name_id, found.reason) == (None, "no name")


def test_two_names_too_close_to_tell_apart_are_refused(monkeypatch):
    # A whitelist whose two entries look the same: the margin rule names both.
    real = names.name_mask
    monkeypatch.setattr(names, "NAMES", {**NAMES, "kanone_2": NAMES["kanone"]})
    monkeypatch.setattr(names, "name_mask", lambda name_id: real(name_id.removesuffix("_2")))
    found = match_name(_line(real("kanone")), TOP, NAME_ANCHOR)
    assert found.name_id is None
    assert found.reason in ("kanone or kanone_2", "kanone_2 or kanone")
    monkeypatch.setattr(names, "MIN_MARGIN", 0.0)
    assert match_name(_line(real("kanone")), TOP, NAME_ANCHOR).name_id in ("kanone", "kanone_2")


def test_every_mask_starts_and_ends_with_letters():
    for name_id in NAMES:
        mask = name_mask(name_id)
        assert mask.shape[0] == NAME_BAND[1] - NAME_BAND[0]
        assert mask[:, 0].any() and mask[:, -1].any()


@pytest.mark.parametrize("name", ["menu_live_sparkle_a", "menu_live_sparkle_b"])
def test_the_sparkle_of_a_glowing_neu_icon_is_no_letter(name, monkeypatch):
    # Live 18.12.: on every third frame the sparkle of the Neu icons puts 1..3 white
    # pixels at the left edge of the name line; the two looks of a page then differed.
    frame = rig.panel(name)
    reads = [names.match_name(frame, top, NEW_NAME_ANCHOR).name_id for top in (155, 220)]
    assert reads == ["squad_kaserne", "fertigungsstation"]
    monkeypatch.setattr(names, "SPECK_MAX", 0)
    reads = [names.match_name(frame, top, NEW_NAME_ANCHOR).name_id for top in (155, 220)]
    assert None in reads
