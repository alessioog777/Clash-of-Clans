"""The loot reader on real loot rows of enemy villages (tests/data/loot) and damaged ones."""

import cv2
import frames
import numpy as np
import pytest

from cocbot.counters import load_digit_templates, read_left_number, read_number
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.loot import Loot, confirm, format_loot, read_loot
from cocbot.vision import TEMPLATES_DIR

STRIPS = sorted(path.stem for path in (frames.DATA_DIR / "loot").glob("*.png"))
READABLE = [name for name in STRIPS if "_unreadable_" not in name]
UNREADABLE = [name for name in STRIPS if "_unreadable_" in name]


def row_of(name: str) -> str:
    return next(row for row in ("dark_elixir", "elixir", "gold") if name.startswith(row + "_"))


def read(strip, digits, row: str, **kwargs):
    return read_left_number(strip, digits, tint=frames.LOOT_TINTS[row], **kwargs)


@pytest.fixture(scope="module")
def digits():
    return load_digit_templates(TEMPLATES_DIR / "digits")


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_scout_layout().loot


def test_the_test_data_is_complete():
    assert len(READABLE) == 39
    assert len(UNREADABLE) == 2
    values = {
        enemy: tuple(
            int(name.split("_")[-2])
            for row in frames.LOOT_REGIONS
            for name in READABLE
            if row_of(name) == row and name.endswith("_" + enemy)
        )
        for enemy in frames.ENEMIES
    }
    assert values == frames.ENEMIES


@pytest.mark.parametrize("name", READABLE)
def test_every_strip_reads_the_value_in_its_name(digits, name):
    assert read(frames.loot_strip(name), digits, row_of(name)) == int(name.split("_")[-2])


@pytest.mark.parametrize("name", UNREADABLE)
def test_a_strip_with_something_bright_behind_a_digit_reads_none(digits, name):
    assert read(frames.loot_strip(name), digits, row_of(name)) is None


@pytest.mark.parametrize("name", [name for name in READABLE if row_of(name) == "gold"])
def test_gold_is_not_read_without_its_tint(digits, name):
    # The cream digits are too dark in the blue channel: no answer, never a wrong one.
    assert read_left_number(frames.loot_strip(name), digits) is None


@pytest.mark.parametrize("name", READABLE)
def test_the_right_aligned_reader_never_reads_a_loot_strip(digits, name):
    assert read_number(frames.loot_strip(name), digits) is None


def glyph_boxes(strip, row: str) -> list[tuple[int, int, int, int]]:
    """Boxes of the digits of a loot strip, left to right (the run at the left edge)."""
    scale = 255.0 / np.array(frames.LOOT_TINTS[row], np.float32)
    white = (np.clip(strip * scale, 0, 255).min(axis=2) >= 200).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    boxes = sorted(tuple(int(v) for v in stats[i][:4]) for i in range(1, count) if stats[i][3] >= 8)
    run = [boxes[0]]
    for box in boxes[1:]:
        if box[0] - (run[-1][0] + run[-1][2]) > 10:
            break
        run.append(box)
    return run


def blank(strip, box) -> None:
    x, y, w, h = box
    strip[max(0, y - 2) : y + h + 2, max(0, x - 1) : x + w + 1] = (60, 110, 70)


@pytest.mark.parametrize("name", ["gold_229459_e1", "elixir_77367_e8", "dark_elixir_3015_e7"])
@pytest.mark.parametrize("index", [0, 1, -1])
def test_a_number_with_a_missing_digit_reads_none(digits, name, index):
    row = row_of(name)
    strip = frames.loot_strip(name).copy()
    boxes = glyph_boxes(strip, row)
    assert len(boxes) == len(name.split("_")[-2])
    blank(strip, boxes[index])
    assert read(strip, digits, row) is None


def test_a_two_digit_tail_is_not_a_number(digits):
    # "4 227" without its last two digits would be "4 2": the group of three is broken.
    strip = frames.loot_strip("dark_elixir_4227_e1").copy()
    for box in glyph_boxes(strip, "dark_elixir")[-2:]:
        blank(strip, box)
    assert read(strip, digits, "dark_elixir") is None


def test_the_map_right_of_the_number_is_ignored(digits):
    # This row has bright pieces of a building right of its four digits.
    strip = frames.loot_strip("dark_elixir_4227_e1")
    assert len(glyph_boxes(strip, "dark_elixir")) == 4
    assert read(strip, digits, "dark_elixir") == 4227
    strip = frames.loot_strip("elixir_75476_e4").copy()
    strip[4:20, 100:140] = (250, 250, 250)
    assert read(strip, digits, "elixir") == 75476


def test_digits_further_right_on_the_same_line_read_none(digits):
    # Not the number plus map, but a number with a hole in it: no answer.
    strip = frames.loot_strip("elixir_75476_e4").copy()
    strip[:, 90:150] = frames.loot_strip("elixir_77367_e8")[:, 0:60]
    assert read(strip, digits, "elixir") is None


def test_a_digit_like_shape_close_behind_the_number_reads_none(digits):
    strip = frames.loot_strip("elixir_75476_e4").copy()
    boxes = glyph_boxes(strip, "elixir")
    x, y, w, h = boxes[0]
    end = boxes[-1][0] + boxes[-1][2]
    strip[:, end + 2 : end + 2 + w + 2] = strip[:, x - 1 : x + w + 1]
    assert read(strip, digits, "elixir") is None


@pytest.mark.parametrize("shift", [8, 20])
def test_a_number_that_does_not_start_at_the_left_edge_reads_none(digits, shift):
    strip = frames.loot_strip("gold_53853_e4")
    moved = np.full_like(strip, (60, 110, 70))
    moved[:, shift:] = strip[:, :-shift]
    assert read(moved, digits, "gold") is None
    assert read(moved, digits, "gold", max_left_slack=40) == 53853


LIGHT_MAPS = [(250, 245, 240), (235, 225, 215), (255, 255, 255), (215, 205, 200)]


def on_light_map(name: str, colour: tuple[int, int, int]):
    """The strip ``name`` over a flat bright map (snow, light stone): its digits with their
    outline and shadow, everything else in ``colour``. Also returns the digit boxes.
    """
    strip = frames.loot_strip(name)
    row = row_of(name)
    scale = 255.0 / np.array(frames.LOOT_TINTS[row], np.float32)
    scaled = np.clip(np.rint(strip.astype(np.float32) * scale), 0, 255)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        (scaled.min(axis=2) >= 200).astype(np.uint8), connectivity=8
    )
    boxes = glyph_boxes(strip, row)
    cores = [i for i in range(1, count) if tuple(int(v) for v in stats[i][:4]) in boxes]
    assert len(cores) == len(boxes)
    near = cv2.dilate(np.isin(labels, cores).astype(np.uint8), np.ones((3, 3), np.uint8))
    keep = near.copy()
    for down in (1, 2):
        keep[down:] |= near[:-down]
    light = np.empty_like(strip)
    light[:] = colour
    light[keep > 0] = strip[keep > 0]
    return light, boxes


@pytest.mark.parametrize("colour", LIGHT_MAPS)
@pytest.mark.parametrize("name", READABLE)
def test_a_number_over_a_bright_map_is_read(digits, name, colour):
    strip, _ = on_light_map(name, colour)
    assert read(strip, digits, row_of(name)) == int(name.split("_")[-2])


def swallow(strip, box, colour) -> None:
    """Open the outline above a digit: its core becomes one piece with the bright map."""
    x, y, w, _ = box
    strip[0 : y + 3, x + w // 2 : x + w // 2 + 2] = colour


@pytest.mark.parametrize("name", ["gold_247069_e2", "elixir_77367_e8", "dark_elixir_1671_e2"])
def test_digits_that_merge_with_a_bright_map_never_shorten_the_number(digits, name):
    row = row_of(name)
    colour = (255, 255, 255)
    _, boxes = on_light_map(name, colour)
    count = len(boxes)
    # Every single digit, the whole last group of three and everything but the first digit.
    cases = [[i] for i in range(count)] + [list(range(count - 3, count)), list(range(1, count))]
    for case in cases:
        strip, _ = on_light_map(name, colour)
        for index in case:
            swallow(strip, boxes[index], colour)
        assert read(strip, digits, row) is None, case


def test_the_shadow_of_a_swallowed_group_gives_it_away(digits, monkeypatch):
    # "247 069" whose last group merged with the map: only the shadow check knows.
    strip, boxes = on_light_map("gold_247069_e2", (255, 255, 255))
    for box in boxes[3:]:
        swallow(strip, box, (255, 255, 255))
    assert read(strip, digits, "gold") is None
    monkeypatch.setattr("cocbot.counters._shadow_right_of", lambda strip, last: False)
    assert read(strip, digits, "gold") == 247


def test_a_bright_piece_of_map_at_the_border_does_not_hide_the_number(digits):
    # Snow that reaches the top border right above the number used to make it unreadable.
    strip = frames.loot_strip("gold_247069_e2").copy()
    strip[0:3, 20:60] = (255, 255, 255)
    assert read(strip, digits, "gold") == 247069


@pytest.mark.parametrize("name", READABLE)
def test_a_hard_cut_never_changes_a_digit_left_of_it(digits, name):
    # The known limit of the reader: something dark with a sharp edge over the right part
    # of the number. What is read then is None, the number, or its start (the last digit
    # possibly cut into another one); never other digits and never more of them.
    true = name.split("_")[-2]
    row = row_of(name)
    shorter = 0
    for x in range(8, 90, 2):
        strip = frames.loot_strip(name).copy()
        strip[:, x:] = (60, 110, 70)
        value = read(strip, digits, row)
        if value is None or str(value) == true:
            continue
        text = str(value)
        assert len(text) < len(true) or text[:-1] == true[:-1], (x, value)
        assert text[:-1] == true[: len(text) - 1], (x, value)
        shorter += 1
    # The limit is real: some cut reads a shorter number on every strip.
    assert shorter > 0


def test_an_empty_strip_reads_none(digits):
    assert read(frames.texture(3)[76:100, 54:204].copy(), digits, "gold") is None
    assert read(np.full((24, 150, 3), 255, np.uint8), digits, "gold") is None


@pytest.mark.parametrize("tint", [(255, 255), (255, 255, 90), (255, 255, 256), (1.0, 255, 255)])
def test_an_invalid_tint_is_rejected(digits, tint):
    with pytest.raises(VisionError, match="tint"):
        read_left_number(frames.loot_strip("gold_53853_e4"), digits, tint=tint)


@pytest.mark.parametrize("enemy", sorted(frames.ENEMIES))
def test_read_loot_on_an_enemy_frame(layout, enemy):
    frame = frames.enemy_frame(3, frames.enemy_strips(enemy))
    assert read_loot(frame, layout) == Loot(*frames.ENEMIES[enemy])
    assert read_loot(frame, layout).complete


def test_read_loot_after_the_battle_started(layout):
    assert read_loot(frames.enemy_frame(battle=True), layout) == Loot(229459, 260081, 4227)


def test_a_row_without_its_icon_is_not_read(layout):
    assert read_loot(frames.enemy_frame(icons=False), layout) == Loot()
    frame = frames.enemy_frame()
    probe, _ = frames.LOOT_ICONS["elixir"]
    frame[probe.y : probe.y + probe.h, probe.x : probe.x + probe.w] = (27, 218, 255)
    loot = read_loot(frame, layout)
    assert loot == Loot(229459, None, 4227)
    assert not loot.complete


def test_a_row_without_digits_is_none(layout):
    assert read_loot(frames.enemy_frame(loot={"dark_elixir": None}), layout) == Loot(229459, 260081)


@pytest.mark.parametrize(
    "frame",
    [frames.village_frame(1), frames.attack_menu_frame(), frames.clouds_frame(), frames.texture()],
    ids=["village", "attack_menu", "clouds", "texture"],
)
def test_other_screens_have_no_loot(layout, frame):
    assert read_loot(frame, layout) == Loot()


def test_the_village_counters_are_not_mistaken_for_loot(layout):
    # A counter strip of the village, pasted where the loot rows are.
    frame = frames.enemy_frame(loot={"gold": None})
    frames.put(frame, frames.counter_strip("gold_5374895_1"), Point(54, 76))
    assert read_loot(frame, layout).gold is None


def test_read_loot_rejects_a_frame_of_another_size(layout):
    with pytest.raises(VisionError, match="loot row 'gold'"):
        read_loot(frames.enemy_frame()[:90, :100].copy(), layout)
    with pytest.raises(VisionError, match="uint8 BGR"):
        read_loot(frames.enemy_frame()[:, :, 0], layout)


def test_confirm_takes_a_value_two_reads_agree_on():
    first = Loot(100, 200, None)
    assert confirm(None, first, Loot()) == Loot()
    assert confirm(first, Loot(100, 201, None), Loot()) == Loot(100, None, None)
    # A confirmed value stays, also when a later read fails or differs.
    assert confirm(Loot(None, 201, 7), Loot(5, 201, 7), Loot(100)) == Loot(100, 201, 7)


def test_format_loot():
    assert format_loot(Loot(1, None, 3)) == "gold=1 elixir=unknown dark_elixir=3"
    assert format_loot(Loot(1, 2, 3, boosted=True)) == (
        "gold=1 elixir=2 dark_elixir=3 loot_event=yes"
    )


def test_boosted_is_no_value_and_sticks_while_confirming():
    boosted = Loot(1, 2, 3, boosted=True)
    assert boosted == Loot(1, 2, 3) and boosted.complete and not Loot(1, 2, None).complete
    assert confirm(None, boosted, Loot()).boosted
    assert confirm(Loot(1, 2, 3), Loot(1, 2, 3), Loot(boosted=True)) == Loot(1, 2, 3)
    assert confirm(Loot(1, 2, 3), Loot(1, 2, 3), Loot(boosted=True)).boosted
    assert not confirm(Loot(1, 2, 3), Loot(1, 2, 3), Loot()).boosted
