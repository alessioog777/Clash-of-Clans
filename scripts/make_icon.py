"""Draws the icon of Cocbot.exe: a golden "C" around a dot, on a dark rounded square.

    python scripts/make_icon.py cocbot.ico

An own drawing, nothing of the game is in it. ``build_release.py`` calls ``write_icon``.
"""

import struct
import sys
from pathlib import Path

import cv2
import numpy as np

SIZES = (16, 20, 24, 32, 40, 48, 64, 256)
BACK_TOP, BACK_BOTTOM = (30, 44, 66), (12, 18, 26)  # blue, green, red
GOLD_TOP, GOLD_BOTTOM = (130, 220, 255), (30, 150, 226)
SHARP = 4  # drawn so much larger, then made small: smooth edges


def _shade(top: tuple[int, ...], bottom: tuple[int, ...], size: int) -> np.ndarray:
    down = np.linspace(0.0, 1.0, size)[:, None, None]
    return np.array(top) * (1 - down) + np.array(bottom) * down


def draw(size: int) -> np.ndarray:
    """The icon as a BGRA picture of ``size`` pixels."""
    full = size * SHARP
    square, mark = np.zeros((full, full), np.uint8), np.zeros((full, full), np.uint8)
    corner = round(full * 0.22)
    cv2.rectangle(square, (corner, 0), (full - 1 - corner, full - 1), 255, -1)
    cv2.rectangle(square, (0, corner), (full - 1, full - 1 - corner), 255, -1)
    for x in (corner, full - 1 - corner):
        for y in (corner, full - 1 - corner):
            cv2.circle(square, (x, y), corner, 255, -1)
    centre = (full // 2, full // 2)
    ring = round(full * 0.27)
    # Small icons need a thicker line to stay readable.
    line = round(full * (0.17 if size < 32 else 0.13))
    cv2.ellipse(mark, centre, (ring, ring), 0, 48, 312, 255, line)
    for angle in (48, 312):
        end = np.deg2rad(angle)
        point = (round(centre[0] + ring * np.cos(end)), round(centre[1] + ring * np.sin(end)))
        cv2.circle(mark, point, line // 2, 255, -1)
    cv2.circle(mark, centre, round(full * 0.09), 255, -1)
    colour = np.where(
        mark[:, :, None] > 0,
        _shade(GOLD_TOP, GOLD_BOTTOM, full),
        _shade(BACK_TOP, BACK_BOTTOM, full),
    )
    # The colour also outside the square: no dark or bright seam at its edge.
    small = cv2.resize(colour, (size, size), interpolation=cv2.INTER_AREA)
    alpha = cv2.resize(square, (size, size), interpolation=cv2.INTER_AREA)
    return np.dstack([small.round().astype(np.uint8), alpha])


def _bitmap(picture: np.ndarray) -> bytes:
    """The old form inside an .ico: from the bottom up, with an empty mask below."""
    size = len(picture)
    head = struct.pack("<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, 0, 0, 0, 0, 0)
    return head + picture[::-1].tobytes() + bytes((size + 31) // 32 * 4 * size)


def icon() -> bytes:
    parts = []
    for size in SIZES:
        picture = draw(size)
        parts.append(
            cv2.imencode(".png", picture)[1].tobytes() if size == 256 else _bitmap(picture)
        )
    head = struct.pack("<HHH", 0, 1, len(SIZES))
    at = len(head) + 16 * len(SIZES)
    for size, data in zip(SIZES, parts, strict=True):
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    return head + b"".join(parts)


def write_icon(target: Path) -> None:
    target.write_bytes(icon())


if __name__ == "__main__":
    write_icon(Path(sys.argv[1]))
