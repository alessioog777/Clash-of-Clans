"""The loot reader during a loot boost event: yellow digits and a cake icon after each number.

tests/data/loot_boost holds the loot corner (x 0..270, y 70..180, below the enemy's name)
of enemy villages of two events; the file name is the loot shown: gold_elixir_dark.
boost_282674_* and boost_854990_* are from the English game ("Loot Available 2x:"), where
"2x" follows the cake inside the row's strip; boost_2866758_* and boost_5426562_* are from the German one. The other
four are from the event of 28.12.2026 ("Loot Available 3x:") with another cake.
"""

import dataclasses

import cv2
import frames
import pytest

from cocbot import loot as loot_module
from cocbot.counters import load_digit_templates, read_left_number
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.loot import Loot, boost_band, format_loot, read_loot
from cocbot.vision import TEMPLATES_DIR, MatchResult

CORNERS = sorted((frames.DATA_DIR / "loot_boost").glob("boost_*.png"))
CORNER_AT = Point(0, 70)


def values_of(path) -> Loot:
    return Loot(*(int(value) for value in path.stem.split("_")[1:]))


def boost_frame(path, seed: int = 3):
    frame = frames.texture(seed)
    frames.put(frame, cv2.imread(str(path)), CORNER_AT)
    return frame


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_scout_layout().loot


def test_the_test_data_is_complete():
    assert [values_of(path) for path in CORNERS] == [
        Loot(1496355, 918666, 12408),
        Loot(282674, 813326, 16452),
        Loot(2866758, 3370816, 22754),
        Loot(500727, 867921, 8520),
        Loot(5426562, 4374398, 45634),
        Loot(784575, 427371, 17883),
        Loot(854990, 1187464, 23508),
    ]


def test_the_shipped_layout_knows_the_boost(layout):
    assert layout.boost is not None
    assert layout.boost.tint == (102, 255, 255)
    assert 0.5 <= layout.boost.min_score < 0.75


@pytest.mark.parametrize("path", CORNERS, ids=lambda path: path.stem)
def test_a_boosted_village_reads_its_loot(layout, path):
    loot = read_loot(boost_frame(path), layout)
    assert loot == values_of(path)
    assert loot.boosted
    assert format_loot(loot).endswith(" loot_event=yes")


ENGLISH = [path for path in CORNERS if path.stem.split("_")[1] in ("282674", "854990")]
CAKES = range(len(frames.shipped_scout_layout().loot.boost.templates))


@pytest.mark.parametrize("path", ENGLISH, ids=lambda path: path.stem)
def test_the_english_2x_behind_the_marker_is_not_read(layout, path):
    # Uncut, the "2x" right of the cake lies in the strip on the number's baseline: the
    # reader takes its 2 for a lost digit (unless the strip's edge cuts it off). Cut at
    # the cake every number is read.
    frame = boost_frame(path)
    loot = read_loot(frame, layout)
    uncut = [
        read_left_number(row.region.crop(frame), layout.digits, tint=layout.boost.tint)
        for row in layout.rows
    ]
    expected = [getattr(values_of(path), row.name) for row in layout.rows]
    assert None in uncut
    assert all(value in (None, shown) for value, shown in zip(uncut, expected, strict=True))
    assert [getattr(loot, row.name) for row in layout.rows] == expected


@pytest.mark.parametrize("path", CORNERS, ids=lambda path: path.stem)
def test_without_the_boost_marker_the_boosted_loot_is_not_read(layout, path):
    # The yellow digits do not scale to white with the normal tints.
    assert read_loot(boost_frame(path), dataclasses.replace(layout, boost=None)) == Loot()


@pytest.mark.parametrize("path", CORNERS, ids=lambda path: path.stem)
def test_a_covered_marker_leaves_the_row_unread(layout, path):
    frame = boost_frame(path)
    gold = layout.rows[0]
    band = boost_band(gold)
    # Grey over the marker: the row is no boost row, its yellow digits are not read.
    frame[band.y : band.y + band.h, gold.region.x + 100 : band.x + band.w] = (90, 90, 90)
    loot = read_loot(frame, layout)
    assert loot.gold is None
    assert (loot.elixir, loot.dark_elixir) == (values_of(path).elixir, values_of(path).dark_elixir)


@pytest.mark.parametrize("cake_of", CAKES)
@pytest.mark.parametrize("path", CORNERS, ids=lambda path: path.stem)
def test_a_marker_right_at_the_icon_reads_none(layout, path, cake_of):
    frame = boost_frame(path)
    gold = layout.rows[0]
    cake = layout.boost.templates[cake_of].image
    # Digits wiped and the marker put where the number starts.
    frame[gold.region.y : gold.region.y + gold.region.h, gold.region.x : band_end(gold)] = (
        40,
        60,
        40,
    )
    frames.put(frame, cake, Point(gold.region.x + 2, gold.region.y - 2))
    assert read_loot(frame, layout).gold is None


@pytest.mark.parametrize("path", CORNERS, ids=lambda path: path.stem)
def test_a_false_marker_match_inside_the_number_never_cuts_it_short(layout, path, monkeypatch):
    real = loot_module.match_in_region
    for shift in range(0, 100):

        def shifted(frame, template, region, shift=shift):
            match = real(frame, template, region)
            return MatchResult(1.0, Point(match.location.x - shift, match.location.y))

        monkeypatch.setattr(loot_module, "match_in_region", shifted)
        loot = read_loot(boost_frame(path), layout)
        for name in ("gold", "elixir", "dark_elixir"):
            assert getattr(loot, name) in (None, getattr(values_of(path), name)), (shift, name)


# The dark elixir row of boost_5426562_4374398_45634: "45" ends at x 26, "634" starts at
# x 33 (strip columns); the 6 is at 33..44, the 3 at 46..55, the 4 at 56..68.
SHORT_CORNER = next(path for path in CORNERS if path.stem.startswith("boost_5426562"))
_GROUP_GAP_X = 29


def short_number_frame(kind: str):
    """The 45634 frame with its dark elixir row changed to a shorter or snowy number."""
    frame = boost_frame(SHORT_CORNER)
    background = frames.texture(3)
    dark = frames.shipped_scout_layout().loot.rows[2]
    band = boost_band(dark)
    rows = slice(band.y, band.y + band.h)
    left, right, cut = dark.region.x, band.x + band.w, _GROUP_GAP_X
    if kind in ("634", "tall"):  # the first group taken away, "634" moved to the left edge
        frame[rows, left : right - cut] = frame[rows, left + cut : right].copy()
        frame[rows, right - cut : right] = background[rows, right - cut : right]
    if kind == "tall":  # snow on top of the 4, not reaching the strip's edge (17 px tall)
        frame[dark.region.y + 2 : dark.region.y + 8, left + 32 : left + 34] = (102, 255, 255)
    elif kind == "45":  # the second group and the marker taken away
        frame[rows, left + cut : right] = background[rows, left + cut : right]
    elif kind == "snow":  # snow joins the 6, the 3 and the 4 to the strip's top edge
        for x in (37, 49, 60):
            frame[dark.region.y : dark.region.y + 7, left + x : left + x + 2] = (102, 255, 255)
    return frame


@pytest.mark.parametrize(
    ("kind", "value"), [("634", 634), ("45", 45), ("snow", 45634), ("tall", 634)]
)
def test_a_marker_match_at_any_column_never_shortens_a_number(layout, monkeypatch, kind, value):
    frame = short_number_frame(kind)
    dark = layout.rows[2]
    real = loot_module.match_in_region
    for width in range(1, dark.region.w + 1):

        def at_width(frame, template, region, width=width):
            if region != boost_band(dark):
                return real(frame, template, region)
            return MatchResult(1.0, Point(dark.region.x + width, region.y))

        monkeypatch.setattr(loot_module, "match_in_region", at_width)
        assert read_loot(frame, layout).dark_elixir in (None, value), width


def test_a_short_number_is_still_read_before_its_marker(layout, monkeypatch):
    # Cut right after the number (where the real marker would be), the number is read.
    dark = layout.rows[2]
    real = loot_module.match_in_region
    for kind, value, width in (("634", 634, 46), ("45", 45, 34)):

        def at_width(frame, template, region, width=width):
            if region != boost_band(dark):
                return real(frame, template, region)
            return MatchResult(1.0, Point(dark.region.x + width, region.y))

        monkeypatch.setattr(loot_module, "match_in_region", at_width)
        assert read_loot(short_number_frame(kind), layout).dark_elixir == value


def test_something_like_a_digit_behind_the_marker_leaves_the_row_unread(layout):
    # A yellow thing of the scenery behind the cake of the elixir row.
    path = frames.DATA_DIR / "loot_boost" / "doubtful_2155641_2151237_25965.png"
    assert read_loot(boost_frame(path), layout) == Loot(2155641, None, 25965)


def test_each_event_needs_the_picture_of_its_own_cake(layout):
    for index, corner in ((0, "boost_282674"), (1, "boost_784575")):
        path = next(path for path in CORNERS if path.stem.startswith(corner))
        others = tuple(t for i, t in enumerate(layout.boost.templates) if i != index)
        boost = dataclasses.replace(layout.boost, templates=others)
        assert read_loot(boost_frame(path), layout) == values_of(path)
        assert read_loot(boost_frame(path), dataclasses.replace(layout, boost=boost)) == Loot()


def band_end(row) -> int:
    band = boost_band(row)
    return band.x + band.w


@pytest.mark.parametrize("enemy", sorted(frames.ENEMIES))
def test_an_enemy_without_the_event_reads_as_before(layout, enemy):
    frame = frames.enemy_frame(3, frames.enemy_strips(enemy))
    assert read_loot(frame, layout) == read_loot(frame, dataclasses.replace(layout, boost=None))
    assert read_loot(frame, layout) == Loot(*frames.ENEMIES[enemy])
    assert not read_loot(frame, layout).boosted


def test_other_screens_still_have_no_loot(layout):
    for frame in (frames.village_frame(1), frames.attack_menu_frame(), frames.texture()):
        assert read_loot(frame, layout) == Loot()


def test_a_yellow_tint_is_accepted_by_the_reader():
    digits = load_digit_templates(TEMPLATES_DIR / "digits")
    assert read_left_number(frames.loot_strip("gold_53853_e4"), digits, tint=(96, 255, 255)) == (
        53853
    )
    with pytest.raises(VisionError, match="tint"):
        read_left_number(frames.loot_strip("gold_53853_e4"), digits, tint=(95, 255, 255))
