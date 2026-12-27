"""What the Builder's Apprentice shows: his label beside the open builder menu, his
dialog and the "Speed up ...?" popup. Pure: no I/O besides templates.

Measured on the English captures of 22.12. at 1200x750 (``captures/en/lab``):

* 031843 v0: the builder menu open; over the village left of the panel a dark label
  "Available" with the apprentice's face (024414 forge2: "Unlock" there, another face).
* 032017 appr: after a tap on the face, the dialog "Builder's Apprentice Level 3": rows
  of busy upgrades (name, timer, green "Assign"), at the bottom the green "Upgrade 750
  <gem>" (never a target) and the grey box "Ready to work!".
* 032051 appr2: after "Assign": the popup "Speed up the Archer Tower?" with the green
  "Confirm" that carries the apprentice's face (no gem), its red X.
* 032113 appr3: after "Confirm": "Job in progress", no "Assign" left, "Time left:".

Every reader prefers no answer to a wrong one: a template counts only with a high
correlation and a small mean difference at the match (a dimmed copy correlates too); a
timer is read only when every glyph is a digit or "H"/"M" (``items_vision``).
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _candidates
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.items_vision import glyph_minutes
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

FRAME = Size(1200, 750)
TEMPLATE_DIR = TEMPLATES_DIR / "apprentice"
MIN_SCORE = 0.85
MAX_DIFF = 30.0

# Where each template is looked for.
AREAS = {
    "available": Region(660, 240, 140, 45),
    "face": Region(745, 235, 58, 58),
    "title": Region(330, 25, 420, 55),
    "dialog_x": Region(1075, 25, 70, 65),
    "ready": Region(980, 610, 160, 85),
    "time_left": Region(990, 610, 140, 50),
    "speed_up": Region(340, 125, 260, 60),
    "confirm": Region(455, 515, 290, 105),
    "popup_x": Region(860, 110, 80, 80),
    "job": Region(565, 235, 175, 40),
}
# The rows of the dialog's list: their "Assign" buttons lie in this band; a row cut by
# the list's lower edge (about y 590) has no whole button in it.
ASSIGN_AREA = Region(990, 280, 130, 312)
# Rows found closer than this (vertically) are one row.
ROW_DISTANCE = 30
# So much of the face is looked for on 16:9: right of it the template shows the map.
FACE_WIDE = 16
# A lit "Assign": the median of its lower half (BGR) is this green (dimmed: G about 106).
GREEN_MIN_G, GREEN_MAX_R, GREEN_MAX_B = 180, 170, 110
# The timer of a row: left of its button, in the bar right of the stopwatch; read at
# TIMER_SCALE (the glyphs then have the size of the counter font).
TIMER_X = (830, 990)
TIMER_DY = (-16, 16)
TIMER_SCALE = 0.85
# Glyphs lower than this (scaled) are the bar's highlight or specks, not text.
GLYPH_MIN_H = 8
# The green "Upgrade 750 <gem>" of the dialog: no input may land here, ever.
GEM_BUTTON = Region(555, 600, 425, 105)


@dataclass(frozen=True)
class AssignRow:
    # Centre of the row's lit "Assign".
    button: Point
    # Minutes left on the row's timer; None when it is not read.
    minutes: int | None


@cache
def template(name: str) -> Template:
    return load_template(TEMPLATE_DIR / f"{name}.png")


def _require(frame: Frame) -> None:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[:2] != (FRAME.height, FRAME.width)
    ):
        raise VisionError(f"the apprentice readers need a uint8 BGR frame of {FRAME}")


def score(frame: Frame, name: str) -> float:
    """Correlation of template ``name`` in its area (0 when the difference is too big)."""
    _require(frame)
    tpl = template(name)
    match = match_in_region(frame, tpl, AREAS[name])
    return match.score if difference(frame, tpl, match) <= MAX_DIFF else 0.0


def found(frame: Frame, name: str) -> Point | None:
    """Centre of template ``name`` when it is clearly in its area."""
    _require(frame)
    tpl = template(name)
    match = match_in_region(frame, tpl, AREAS[name])
    if match.score < MIN_SCORE or difference(frame, tpl, match) > MAX_DIFF:
        return None
    h, w = tpl.image.shape[:2]
    return Point(match.location.x + w // 2, match.location.y + h // 2)


def available_face(frame: Frame) -> Point | None:
    """The apprentice's face beside the open menu when his label reads "Available"."""
    if found(frame, "available") is None:
        return None
    if not scaled.wide():
        return found(frame, "face")
    whole = template("face").image
    face = Template("face", np.ascontiguousarray(whole[:, :FACE_WIDE]))
    match = match_in_region(frame, face, AREAS["face"])
    if match.score < MIN_SCORE or difference(frame, face, match) > MAX_DIFF:
        return None
    h, w = whole.shape[:2]
    return Point(match.location.x + w // 2, match.location.y + h // 2)


def dialog_shown(frame: Frame) -> bool:
    """The apprentice's dialog with its red X, no popup over it."""
    return (
        found(frame, "title") is not None
        and found(frame, "dialog_x") is not None
        and found(frame, "popup_x") is None
    )


def ready(frame: Frame) -> bool:
    """The dialog's bottom right reads "Ready to work!" (not "Time left:")."""
    return found(frame, "ready") is not None and found(frame, "time_left") is None


def working(frame: Frame) -> bool:
    """The dialog shows a job in progress ("Job in progress" or "Time left:")."""
    return found(frame, "job") is not None or found(frame, "time_left") is not None


def _lit(frame: Frame, center: Point) -> bool:
    tpl = template("assign").image
    h, w = tpl.shape[:2]
    lower = frame[center.y : center.y + h // 2, center.x - w // 2 : center.x + w // 2]
    b, g, r = np.median(lower.reshape(-1, 3), axis=0)
    return g >= GREEN_MIN_G and r <= GREEN_MAX_R and b <= GREEN_MAX_B


def _peaks(frame: Frame) -> list[Point]:
    """Centres of every clear "Assign" in ASSIGN_AREA, top to bottom."""
    crop = np.ascontiguousarray(ASSIGN_AREA.crop(frame))
    image = scaled.fitted(crop, template("assign").image)
    h, w = image.shape[:2]
    result = np.nan_to_num(cv2.matchTemplate(crop, image, cv2.TM_CCOEFF_NORMED), nan=0.0)
    tops: list[Point] = []
    peaks = zip(*np.nonzero(result >= MIN_SCORE), strict=True)
    for y, x in sorted(peaks, key=lambda p: -result[p]):
        at = Point(ASSIGN_AREA.x + int(x), ASSIGN_AREA.y + int(y))
        if any(abs(at.y - top.y) < ROW_DISTANCE for top in tops):
            continue
        if scaled.difference(frame[at.y : at.y + h, at.x : at.x + w], image) <= MAX_DIFF:
            tops.append(at)
    return sorted((Point(top.x + w // 2, top.y + h // 2) for top in tops), key=lambda p: p.y)


def read_timer(frame: Frame, y: int) -> int | None:
    """Minutes left on the timer of the row whose button centre is at ``y``."""
    _require(frame)
    strip = frame[y + TIMER_DY[0] : y + TIMER_DY[1], TIMER_X[0] : TIMER_X[1]]
    small = cv2.resize(strip, None, fx=TIMER_SCALE, fy=TIMER_SCALE, interpolation=cv2.INTER_AREA)
    glyphs = [g for g in _candidates(np.ascontiguousarray(small)) if g.h >= GLYPH_MIN_H]
    if not glyphs or any(glyph.edge for glyph in glyphs):
        return None
    # A row that takes days was unread at 16:10, and the shortest of the others was taken.
    return glyph_minutes(glyphs, days=scaled.wide())


def assign_rows(frame: Frame) -> list[AssignRow]:
    """The rows of the dialog's list with a lit "Assign", top to bottom."""
    _require(frame)
    return [
        AssignRow(point, read_timer(frame, point.y))
        for point in _peaks(frame)
        if _lit(frame, point) and not _inside(point, GEM_BUTTON)
    ]


def soonest(rows: list[AssignRow]) -> AssignRow | None:
    """The row whose timer ends first (the upper one of a tie); None when no timer is
    read."""
    timed = [row for row in rows if row.minutes is not None]
    return min(timed, key=lambda row: row.minutes or 0) if timed else None


def confirm_button(frame: Frame) -> Point | None:
    """The green "Confirm" (with the apprentice's face, no gem) of "Speed up ...?"."""
    if found(frame, "speed_up") is None or found(frame, "popup_x") is None:
        return None
    point = found(frame, "confirm")
    if point is None or _inside(point, GEM_BUTTON):
        return None
    return point


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h
