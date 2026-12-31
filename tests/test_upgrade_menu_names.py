"""The name whitelist of the builder menu: every mask against every other, prefixes, and
the rules that keep a name from being guessed."""

import menu_rig as rig
import numpy as np
import pytest

from cocbot import upgrade_menu_names as names
from cocbot.upgrade_menu_layout import (
    BUSY_NAME_ANCHOR,
    BUSY_NAME_BAND,
    NAME_ANCHOR,
    NAME_BAND,
    NEW_NAME_ANCHOR,
)
from cocbot.upgrade_menu_names import NAMES, match_name, name_mask, name_masks
from cocbot.upgrade_menu_vision import read_page

TOP = 200
# The names with a mask in the font of an idle row: every name (the Archer Queen's idle
# row was cut on live 22.12.).
MASKED = [name_id for name_id in NAMES if name_mask(name_id) is not None]
# Every cut of a name: (name, cut number, mask). Further cuts: name_crafting_station@2.
CUTS = [
    (name_id, number, mask)
    for name_id in MASKED
    for number, mask in enumerate(name_masks(name_id), start=1)
]
# The names cut in the font of a row in progress.
BUSY = [name_id for name_id in NAMES if name_mask(name_id, busy=True) is not None]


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


def test_every_name_has_an_idle_mask_and_the_busy_ones_are_known():
    assert set(MASKED) == set(NAMES)
    assert set(BUSY) == {
        "archer_queen",
        "cannon",
        "archer_tower",
        "barbarian_king",
        "squad_barracks",
        "grand_warden",
        "army_camp",
        "scattershot",
        "monolith",
    }
    assert [len(name_masks(name_id)) for name_id in MASKED].count(1) == len(MASKED) - 6
    for name_id in ("crafting_station", "spiky_tower", "spell_factory", "longshot"):
        assert len(name_masks(name_id)) == 2
    assert name_masks("archer_queen", busy=True)[0] is name_mask("archer_queen", busy=True)


@pytest.mark.parametrize("name_id", MASKED)
def test_every_name_reads_as_itself(name_id):
    found = match_name(_line(name_mask(name_id)), TOP, NAME_ANCHOR)
    assert (found.name_id, found.count) == (name_id, 1)
    assert found.score == pytest.approx(1.0)


# A name that is the start of another one: such a row "Bomb Tower" fits both, and "Bomb" cut
# off it is that name. The longer one that fits wins.
STARTS = {"bomb_tower": "bomb"}


def _reads(mask: np.ndarray) -> set[str]:
    """What the cuts of ``mask`` between two letters are read as."""
    found = {match_name(_line(mask[:, :w]), TOP, NAME_ANCHOR).name_id for w in _cuts(mask)}
    return found - {None}


def test_the_only_names_that_start_another_one_are_known():
    texts = {name_id: entry[0] for name_id, entry in names.NAMES.items()}
    pairs = {b: a for a in texts for b in texts if texts[b].startswith(texts[a] + " ")}
    assert pairs == STARTS


def test_no_mask_scores_near_another_name():
    # The confusion matrix: each name drawn, every other mask scored on it. The closest
    # pair (0.65) stays far below MIN_SCORE.
    worst = 0.0
    for name_id in MASKED:
        band = names._band(_line(name_mask(name_id)), TOP)
        first = int(np.argmax(band[names.SHIFT : -names.SHIFT].any(axis=0)))
        scores = names.mask_scores(band, first)
        assert max(scores, key=lambda other: scores[other][0]) == name_id
        others = set(MASKED) - {name_id, STARTS.get(name_id)}
        worst = max([worst, *(scores[other][0] for other in others)])
    assert worst < names.MIN_SCORE
    assert worst > 0.6  # the margin to it is known, not luck (0.65 measured)


@pytest.mark.parametrize("name_id", MASKED)
def test_a_name_cut_between_any_two_letters_is_no_name(name_id):
    # "Archer" alone must not read as the tower, "Giant" not as "Giant Bomb": a prefix of
    # a whitelisted name is never accepted.
    assert _reads(name_mask(name_id)) == ({STARTS[name_id]} if name_id in STARTS else set())


def test_the_end_rule_refuses_a_prefix_that_the_score_would_take():
    mask = name_mask("archer_tower")
    found = match_name(_line(mask[:, :124]), TOP, NAME_ANCHOR)  # "Archer Towe"
    assert found.score >= names.MIN_SCORE
    assert (found.name_id, found.reason) == (None, "archer_tower does not end there")


def test_a_name_with_more_letters_after_it_is_no_name():
    # "Bomb" followed by more text that is not "x N".
    mask = name_mask("bomb")
    tail = name_mask("wall")
    gap = np.zeros((mask.shape[0], 8), np.float32)
    found = match_name(_line(np.hstack([mask, gap, tail])), TOP, NAME_ANCHOR)
    assert (found.name_id, found.reason) == (None, "text after bomb")


def test_a_name_that_starts_elsewhere_is_no_name():
    found = match_name(_line(name_mask("cannon"), x=NAME_ANCHOR + 12), TOP, NAME_ANCHOR)
    assert found.name_id is None
    assert found.reason.startswith("text starts at x")


def test_an_empty_name_line_is_no_name():
    found = match_name(np.full((750, 1200, 3), 40, np.uint8), TOP, NAME_ANCHOR)
    assert (found.name_id, found.reason) == (None, "no name")


def test_two_names_too_close_to_tell_apart_are_refused(monkeypatch):
    # A whitelist whose two entries look the same: the margin rule names both.
    real = names.name_mask
    monkeypatch.setattr(names, "NAMES", {**NAMES, "cannon_2": NAMES["cannon"]})
    monkeypatch.setattr(
        names, "name_mask", lambda name_id, busy=False: real(name_id.removesuffix("_2"), busy)
    )
    found = match_name(_line(real("cannon")), TOP, NAME_ANCHOR)
    assert found.name_id is None
    assert found.reason in ("cannon or cannon_2", "cannon_2 or cannon")
    monkeypatch.setattr(names, "MIN_MARGIN", 0.0)
    assert match_name(_line(real("cannon")), TOP, NAME_ANCHOR).name_id in ("cannon", "cannon_2")


def test_every_mask_starts_and_ends_with_letters():
    for name_id in MASKED:
        mask = name_mask(name_id)
        assert mask.shape[0] == NAME_BAND[1] - NAME_BAND[0]
        assert mask[:, 0].any() and mask[:, -1].any()


@pytest.mark.parametrize("speck", [1, 2, 3])
def test_the_sparkle_of_a_glowing_new_icon_is_no_letter(speck, monkeypatch):
    # Live 18.12. (German game): on every third frame the sparkle of the New icons put 1..3
    # white pixels at the left edge of the name line. Painted here on the two New rows.
    frame = rig.panel("menu_e01_p1").copy()
    tops = (199, 265)
    for top in tops:
        y = top + NAME_BAND[0] + 6
        frame[y, NEW_NAME_ANCHOR - 4 : NEW_NAME_ANCHOR - 4 + speck] = 255
    reads = [names.match_name(frame, top, NEW_NAME_ANCHOR).name_id for top in tops]
    assert reads == ["squad_barracks", "crafting_station"]
    monkeypatch.setattr(names, "SPECK_MAX", 0)
    monkeypatch.setattr(names, "PICTURE_MAX", 0)
    reads = [names.match_name(frame, top, NEW_NAME_ANCHOR).name_id for top in tops]
    assert reads == [None, None]


def test_the_busy_queen_is_read_in_the_font_of_a_row_in_progress():
    found = match_name(rig.panel("menu_e01_p1"), 65, BUSY_NAME_ANCHOR, busy=True)
    assert (found.name_id, found.count) == ("archer_queen", 1)
    # In the font of an idle row nothing fits there.
    assert match_name(rig.panel("menu_e01_p1"), 65, NAME_ANCHOR).name_id is None


@pytest.mark.parametrize(("name_id", "number"), [(n, k) for n, k, _ in CUTS])
def test_every_cut_reads_as_its_name_and_no_other_comes_near(name_id, number):
    mask = name_masks(name_id)[number - 1]
    found = match_name(_line(mask), TOP, NAME_ANCHOR)
    assert (found.name_id, found.count) == (name_id, 1)
    band = names._band(_line(mask), TOP)
    first = int(np.argmax(band[names.SHIFT : -names.SHIFT].any(axis=0)))
    scores = names.mask_scores(band, first)
    others = set(NAMES) - {name_id, STARTS.get(name_id)}
    assert max(scores[other][0] for other in others) < names.MIN_SCORE


@pytest.mark.parametrize(("name_id", "number"), [(n, k) for n, k, _ in CUTS])
def test_no_cut_between_two_letters_is_a_name(name_id, number):
    assert _reads(name_masks(name_id)[number - 1]) <= {STARTS.get(name_id)}


def _busy_line(mask: np.ndarray) -> np.ndarray:
    frame = np.full((750, 1200, 3), 40, np.uint8)
    height, width = mask.shape
    y = TOP + BUSY_NAME_BAND[0]
    frame[y : y + height, BUSY_NAME_ANCHOR : BUSY_NAME_ANCHOR + width][mask > 0] = 255
    return frame


@pytest.mark.parametrize("name_id", BUSY)
def test_every_busy_name_reads_as_itself_and_no_prefix_does(name_id):
    # "Archer" of the busy tower is neither the tower nor the busy queen.
    mask = name_mask(name_id, busy=True)
    found = match_name(_busy_line(mask), TOP, BUSY_NAME_ANCHOR, busy=True)
    assert (found.name_id, found.score) == (name_id, pytest.approx(1.0))
    band = names._band(_busy_line(mask), TOP, busy=True)
    first = int(np.argmax(band[names.SHIFT : -names.SHIFT].any(axis=0)))
    scores = names.mask_scores(band, first, busy=True)
    assert max(scores[other][0] for other in BUSY if other != name_id) < names.MIN_SCORE
    for width in _cuts(mask):
        cut = _busy_line(mask[:, :width])
        assert match_name(cut, TOP, BUSY_NAME_ANCHOR, busy=True).name_id is None, width


def _read(name: str) -> list[tuple[str | None, int | None]]:
    """(name, count) of the whole rows of a page."""
    page = read_page(rig.panel(name))
    return [(row.name_id, row.count) for row in page.rows if not row.partial]


def test_the_longer_of_two_names_that_fit_wins():
    """Both "Bomb" and "Bomb Tower" fit a row "Bomb Tower"; only "Bomb" fits a row "Bomb"."""
    scores = {"bomb": (0.99, 6, 40), "bomb_tower": (0.93, 6, 118), "wall": (0.5, 6, 30)}
    assert names._ranked(scores)[0] == "bomb_tower"
    assert names._ranked({**scores, "bomb_tower": (0.4, 6, 118)})[0] == "bomb"
    # Not the start of the other name: the better one, and the margin decides.
    assert names._ranked({"wall": (0.99, 6, 30), "bomb": (0.95, 6, 40)}) == ["wall", "bomb"]


def test_the_list_of_a_town_hall_19_account_is_read_whole():
    """25.12.: names of the high town halls, times in two parts ("12d 12h"), "x 3" in
    front of them, and the Smasher, whose picture reaches into the name line."""
    assert _read("menu_th19_p1") == [
        ("spiky_tower", 2),
        ("wall", 9),
        ("wall", 16),
        ("hero_hall", 1),
        ("pet_house", 1),
        ("grand_warden", 1),
        ("spell_factory", 1),
        ("army_camp", 4),
    ]
    assert _read("menu_th19_p2") == [
        ("smasher", 1),
        ("wall", 150),
        ("laboratory", 1),
        ("blacksmith", 1),
        ("clan_castle", 1),
        ("air_defense", 1),
        ("spring_trap", 9),
        ("air_bomb", 1),
    ]
    assert _read("menu_th19_p3") == [
        ("multi_archer_tower", 3),
        ("firespitter", 2),
        ("ricochet_cannon", 3),
        ("builder_hut", 3),
        ("scattershot", 2),
        ("x_bow", 4),
        ("air_defense", 4),
        ("spell_tower", 2),
    ]
    # "Bomb" is the start of "Bomb Tower".
    assert _read("menu_th19_p4") == [
        ("bomb_tower", 2),
        ("hidden_tesla", 5),
        ("mortar", 4),
        ("builder_hut", 2),
        ("wizard_tower", 1),
        ("air_defense", 1),
        ("giga_bomb", 1),
        ("skeleton_trap", 4),
    ]
