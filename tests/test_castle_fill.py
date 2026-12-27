"""How full the clan castle looks in the army editor (``castle_look.castle_fill``)."""

import cv2
import frames
import numpy as np
import pytest

from cocbot.castle_look import ADD, CARDS, WARNING, Fill, castle_fill, request_free, request_ready
from cocbot.geometry import Point

ROW_AT = Point(520, 508)
FULL, NOT_FULL, UNKNOWN = Fill.FULL, Fill.NOT_FULL, Fill.UNKNOWN


def row(name: str):
    frame = frames.texture(3)
    frames.put(frame, frames.data(f"castle/row_{name}.png"), ROW_AT)
    return frame


@pytest.mark.parametrize(
    ("name", "fill", "ready"),
    [
        ("full", FULL, False),
        # The counters say 55/55 here, too: they count what is only wished for.
        ("wished", NOT_FULL, True),
        # The same while a request waits: another one costs gems.
        ("price", NOT_FULL, False),
        ("one_dim", NOT_FULL, True),
        ("empty", NOT_FULL, True),
        # Every card is lit, but a siege machine is missing; no clan can be asked.
        ("no_siege", NOT_FULL, False),
    ],
)
def test_how_full_the_castle_is(name, fill, ready):
    frame = row(name)
    assert castle_fill(frame) is fill and request_ready(frame) is ready


def test_a_full_castle_has_the_plus_in_grey():
    assert request_free(row("full")) and not request_ready(row("full"))


def test_a_small_castle_is_full_with_two_cards():
    """Made from the one without a siege machine: no red "!" behind the counters."""
    frame = row("no_siege")
    frame[WARNING.y : WARNING.y + WARNING.h, 770:800] = (45, 60, 85)
    assert castle_fill(frame) is FULL


def dimmed(frame, x: int, width: int):
    """The card at ``x`` as one that is only wished for; "Add" and the bin stay as they are."""
    card = frame[CARDS.y : CARDS.y + CARDS.h, x : x + width]
    card[:] = np.clip(card * 0.5 + np.array((60, 72, 95)) * 0.5, 0, 185).astype("uint8")
    return frame


@pytest.mark.parametrize(
    ("x", "width"),
    # A whole card; then what is seen of one between lit ones when 9, 10 or 12 share the row.
    [(631, 82), (650, 35), (653, 31), (657, 25), (643, 25), (535, 82), (813, 82)],
)
def test_one_dim_card_is_enough(x, width):
    assert castle_fill(dimmed(row("full"), x, width)) is NOT_FULL


def test_a_green_add_is_enough():
    frame = row("full")
    frame[ADD.y : ADD.y + ADD.h, ADD.x : ADD.x + ADD.w] = (57, 205, 134)
    assert castle_fill(frame) is NOT_FULL


@pytest.mark.parametrize("quality", [95, 80, 60, 40])
def test_a_full_castle_with_noise_in_the_picture(quality):
    packed = cv2.imencode(".jpg", row("full"), [cv2.IMWRITE_JPEG_QUALITY, quality])[1]
    assert castle_fill(cv2.imdecode(packed, cv2.IMREAD_COLOR)) is FULL


def test_what_is_unclear_is_not_known():
    assert castle_fill(frames.texture(3)) is UNKNOWN
    assert castle_fill((row("full") * 0.5).astype("uint8")) is UNKNOWN, "behind a window"
    assert castle_fill(row("full")[:700]) is UNKNOWN
    frame = row("full")
    frame[514:534, 878:896] //= 2
    assert castle_fill(frame) is UNKNOWN, "the bin says that nothing is in there"
