"""Frames of the enemy team of a war: the scrolled list and the panel of a base.

Drawn from crops without any name (``tests/data/war``); the names in them are invented.
"""

import cv2
import numpy as np
from frames import put, template
from war_game import details_frame, map_frame, war

from cocbot.geometry import Frame, Point
from cocbot.war_names import white_ink

PITCH = 83.25
WINDOW = (224, 232, 232)
VIEW_TOP, VIEW_BOTTOM = 187, 687
# The list from its first to its last position, for ten enemies.
FIRST_TOP = 592
COLORED = (40, 170, 240)
NAMES = ("Anton", "Berta", "Caesar", "Dora", "Emil", "Fritz", "Gustav", "Heinz", "Ida", "Julius")


def write(frame: Frame, text: str, at: Point, color: tuple[int, int, int]) -> None:
    """``text`` as the game draws names: coloured, in a black outline."""
    top, left = max(at.y - 26, 0), max(at.x - 6, 0)
    part = frame[top : at.y + 14, left : left + 24 + 16 * len(text)]
    drawn = np.zeros(part.shape[:2], np.uint8)
    cv2.putText(drawn, text, (at.x - left, at.y - top), cv2.FONT_HERSHEY_SIMPLEX, 0.62, 255, 2)
    # A thicker stroke is no outline: some versions of OpenCV draw it hardly wider.
    outline = cv2.GaussianBlur(cv2.dilate(drawn, np.ones((4, 4), np.uint8)), (0, 0), 0.6)
    for tint, mask in (((0, 0, 0), outline), (color, drawn)):
        share = mask[:, :, None].astype(np.float32) / 255
        part[:] = np.rint(part * (1 - share) + np.array(tint, np.float32) * share)


def number_crop(number: int) -> Frame:
    """ "N." of the list. Above ten it is put together from the digits of the others."""
    if number <= 10:
        return war(f"team_number_{number}")
    tens, ones = divmod(number, 10)
    crop = np.empty((28, 42, 3), np.uint8)
    crop[:] = war("team_number_10")[:, :2].mean(axis=1, keepdims=True)
    left = war(f"team_number_{tens}")[:, 8:25] if tens > 1 else war("team_number_10")[:, 3:12]
    right = (
        war(f"team_number_{ones}")[:, 13 if ones == 1 else 9 :]
        if ones
        else war("team_number_10")[:, 11:40]
    )
    middle = 17
    crop[:, middle - left.shape[1] : middle] = left
    right = right[:, : 42 - middle]
    crop[:, middle : middle + right.shape[1]] = right
    return crop


def row_picture(number: int, stars: int, name: str, badge: bool = True) -> Frame:
    """One row from 3 pixels above its upper edge."""
    row = war("team_row_light" if number % 2 else "team_row_dark").copy()
    row[23:51, 12:54] = number_crop(number)
    # A name with "*" stands for emoji: nothing in it is white.
    write(row, name, Point(118, 28), COLORED if name.startswith("*") else (255, 255, 255))
    if badge:
        width = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 0.62, 2)[0][0]
        put(row, war("team_badge"), Point(121 + width, 13))
    for place in range(stars, 3):
        x = 687 + 19 * place
        row[11:33, x : x + 21] = war("team_star_missing")
    return row


def team_frame(
    first_top: int = FIRST_TOP,
    names: tuple[str, ...] = NAMES,
    stars: dict[int, int] | None = None,
    tab: str = "defenses",
    badge: bool = True,
) -> Frame:
    """The list scrolled so that the row of enemy 1 begins at ``first_top``."""
    frame = details_frame()
    frame[122:690, 116:1084] = WINDOW
    for index, name in enumerate(names):
        top = round(first_top + index * PITCH) - 3
        row = row_picture(index + 1, (stars or {}).get(index + 1, 3), name, badge)
        start, end = max(top, VIEW_TOP), min(top + len(row), VIEW_BOTTOM)
        if start < end:
            frame[start:end, 126:1078] = row[start - top : end - top]
    put(frame, war("team_tabs"), Point(300, 56))
    put(frame, war(f"team_{tab}"), Point(168, 128))
    return frame


def end_top(count: int = 10) -> int:
    """``first_top`` of the list at its end: the last row begins at 616."""
    return round(616 - (count - 1) * PITCH)


def panel_digits(number: int) -> Frame:
    """ "N." of the panel title. Only three numbers were seen there; the others are those of
    the list, in the size and the red of the title."""
    if number in (4, 6, 7):
        return war(f"panel_number_{number}")
    ink = white_ink(number_crop(number))
    ink = cv2.resize(ink, None, fx=0.73 / 0.9, fy=0.73 / 0.9, interpolation=cv2.INTER_AREA)
    return (ink[:, :, None] * np.array((66, 84, 255), np.float32)).astype(np.uint8)


def write_title(frame: Frame, name: str, at: Point) -> None:
    """``name`` as the title of a panel: the picture of the list, smaller and red."""
    paper = np.full((40, 300, 3), 120, np.uint8)
    write(paper, name, Point(6, 28), (255, 255, 255))
    ink = cv2.resize(
        white_ink(paper), None, fx=0.73 / 0.9, fy=0.73 / 0.9, interpolation=cv2.INTER_AREA
    )
    top, left = at.y - 23, at.x - 5
    part = frame[top : top + ink.shape[0], left : left + ink.shape[1]]
    ink = ink[: part.shape[0], : part.shape[1], None]
    part[:] = part * (1 - ink) + ink * np.array((66, 84, 255), np.float32)


def panel_frame(
    number: int = 6,
    name: str = "Fritz",
    *,
    button: bool = True,
    left: bool = True,
    right: bool = True,
    enemy: bool = True,
    header: str = "",
) -> Frame:
    """The panel of a base; ``button``: with the grey "Attack!", else the low one."""
    frame = map_frame(enemy, header or ("ended" if button else "preparation"))
    top, bottom = (505, 738) if button else (566, 680)
    frame[top:bottom, 365:836] //= 3
    cv2.rectangle(frame, (365, top), (835, bottom), (255, 255, 255), 2)
    digits = panel_digits(number)
    put(frame, digits, Point(568 - digits.shape[1], top + 8))
    write_title(frame, name, Point(572, top + 26))
    if left:
        put(frame, template("war/panel_left.png"), Point(306, 594))
    if right:
        put(frame, template("war/panel_right.png"), Point(850, 594))
    if button:
        put(frame, template("war/attack_inactive.png"), Point(690, 578))
    return frame
