"""Drawn frames for the tests of the war planner: profiles and scout views without any name.

The icons and numbers are small crops of 25.12.2026 (``tests/data/profile``, ``war_plan``).
"""

import json
from functools import cache

import cv2
import numpy as np
from frames import DATA_DIR, SIZE, data
from war_game import ground

from cocbot import profile_layout as at
from cocbot import profile_units as pu
from cocbot import war_scout_look as wl
from cocbot.geometry import Frame, Point
from cocbot.vision import load_template

MEMBERS = ("m01", "m08", "m15")
SHIFTS = (406, 0, -405)
COLUMNS = 14


def labels(member: str) -> dict:
    rows = json.loads((DATA_DIR / "profile" / "labels.json").read_text(encoding="utf-8"))
    return next(row for row in rows if row["member"] == member)


def truth(member: str) -> dict[str, int | None]:
    row = labels(member)
    return {
        name: level
        for key, section in at.SECTIONS.items()
        for name, level in zip(section.names, row[key], strict=True)
    }


def icon_of(member: str, name: str) -> Frame:
    i = list(at.SECTION_OF).index(name)
    y, x = at.ICON * (i // COLUMNS), at.ICON * (i % COLUMNS)
    return data(f"profile/{member}.png")[y : y + at.ICON, x : x + at.ICON]


def _paste(frame: Frame, picture: Frame, x: int, y: int, top: int = 0, bottom: int = 750) -> None:
    """What of ``picture`` lies between ``top`` and ``bottom``."""
    first, last = max(top, y), min(bottom, y + picture.shape[0])
    if first < last:
        frame[first:last, x : x + picture.shape[1]] = picture[first - y : last - y]


@cache
def _profile(member: str, shift: int) -> Frame:
    frame = np.full((SIZE.height, SIZE.width, 3), (140, 110, 95), np.uint8)
    view = {"top": at.VIEW_TOP, "bottom": at.VIEW_BOTTOM}
    for name, place in at.HEADERS.items():
        _paste(frame, pu.load_header(name), place.x, place.y + shift, **view)
    for key in at.SECTIONS:
        for name, x, y in at.places(key):
            _paste(frame, icon_of(member, name), x, y + shift, **view)
    hall = load_template(pu.FOLDER / f"hall_{labels(member)['town_hall']}.png").image
    size = (at.HALL.w, at.HALL.h)
    _paste(frame, cv2.resize(hall, size, interpolation=cv2.INTER_CUBIC), at.HALL.x,
           at.HALL.y + shift, **view)  # fmt: skip
    _paste(frame, load_template(wl.FOLDER / "profile_x.png").image, 1040, 66)
    return frame


def profile_frame(member: str, shift: int = 0) -> Frame:
    return _profile(member, shift).copy()


def button(frame: Frame, name: str, middle: Point) -> None:
    picture = load_template(wl.FOLDER / f"{name}.png").image
    height, width = picture.shape[:2]
    _paste(frame, picture, middle.x - width // 2, middle.y - height // 2)


def scout_frame(number: int | None, icon_x: int = 199) -> Frame:
    """The scout view of base ``number`` of 15; None: its number is hidden."""
    frame = ground((90, 140, 130))
    button(frame, "war_map", Point(74, 682))
    button(frame, "arrow_left", Point(435, 678))
    button(frame, "arrow_right", Point(757, 678))
    button(frame, "profile_icon", Point(icon_x, 40))
    if number is not None:
        crop = data("war_plan/numbers.png")[28 * (number - 1) : 28 * number]
        _paste(frame, crop, wl.NUMBER.x, wl.NUMBER.y)
    return frame
