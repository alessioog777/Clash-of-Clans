"""Frames of the hero equipment feature built from real crops, and a fake game.

The crops (``tests/data/equipment``) are cut from the English captures of 22.12.
(``captures/en/lab``) at their place in the 1200x750 frame; none shows a player name. A
frame is a dark canvas with the crops of its screen pasted at their places. Village
frames carry a marker pixel that the fake classifier (``is_village``) looks at.
"""

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot.geometry import Frame, Point

DATA = Path(__file__).parent / "data" / "equipment"
PLACES = {
    "panel_forge": Point(805, 0),
    "counters_forge": Point(605, 15),
    "lab_top": Point(805, 0),
    "lab_tabs": Point(805, 655),
    "face": Point(1070, 555),
    "title": Point(280, 25),
    "x": Point(1070, 22),
    "ore": Point(610, 528),
    "btn": Point(810, 605),
}
# The dialog a row opens and the dialog after its Confirm.
BEFORE = {
    "eternal_tome": "tome2",
    "giant_arrow": "arrow1",
    "healer_puppet": "heal1",
    "dark_orb": "orb1",
    "metal_pants": "pants1",
}
AFTER = {"tome2": "tome3", "tome4": "tome5", "arrow1": "arrow2", "heal1": "heal2",
         "orb1": "orb2", "pants1": "pants2"}  # fmt: skip
# Name tops of the rows on forge2.
ROW_TOPS = {
    "barbarian_puppet": 99,
    "earthquake_boots": 164,
    "giant_arrow": 228,
    "healer_puppet": 294,
    "dark_orb": 359,
    "metal_pants": 425,
    "eternal_tome": 490,
    "rage_gem": 556,
}
MARK = (5, 5)


@cache
def crop(name: str) -> np.ndarray:
    image = cv2.imread(str(DATA / f"{name}.png"))
    assert image is not None, name
    return image


def paste(frame: Frame, name: str, place: str | None = None, image=None) -> None:
    image = crop(name) if image is None else image
    at = PLACES[place or name]
    if place == "title":
        # The crops of long titles start further left; all end at x 920.
        at = Point(920 - image.shape[1], at.y)
    frame[at.y : at.y + image.shape[0], at.x : at.x + image.shape[1]] = image


def canvas(village: bool = False) -> Frame:
    frame = np.full((750, 1200, 3), 38, np.uint8)
    frame[::7, ::5] = (52, 60, 44)
    if village:
        frame[MARK] = (7, 7, 7)
    return frame


def frame_of(screen: str) -> Frame:
    """``village``, ``lab`` (the menu on another tab), ``forge`` or ``dialog:<capture>``."""
    if screen == "village":
        frame = canvas(True)
        paste(frame, "face")
        return frame
    frame = canvas()
    if screen == "lab":
        paste(frame, "lab_top")
        paste(frame, "lab_tabs")
        return frame
    if screen == "forge":
        paste(frame, "panel_forge")
        paste(frame, "counters_forge")
        return frame
    kind, name = screen.split(":")
    assert kind == "dialog", screen
    for part in ("title", "x", "ore", "btn"):
        paste(frame, f"{name}_{part}", part)
    return frame


def is_village(frame: Frame) -> bool:
    return bool((frame[MARK] == (7, 7, 7)).all())


@dataclass
class FakeGame:
    """Walks through the screens on taps. ``menu_opens_on``: "forge" or "lab";
    ``confirm_works``: Confirm leads to the "after" dialog (else the dialog stays)."""

    screen: str = "village"
    menu_opens_on: str = "forge"
    confirm_works: bool = True
    dry_run: bool = False
    taps: list[Point] = field(default_factory=list)
    shots: int = 0

    def screenshot(self) -> Frame:
        self.shots += 1
        return frame_of(self.screen)

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        if self.dry_run:
            return
        screen = self.screen
        if screen == "village" and point.x > 1070 and 560 < point.y < 610:
            self.screen = self.menu_opens_on
        elif screen in ("lab", "forge") and point.x > 1150 and point.y < 50:
            self.screen = "village"
        elif screen == "lab" and point.x > 1000 and point.y > 670:
            self.screen = "forge"
        elif screen == "forge" and 900 < point.x < 1080 and 85 < point.y < 645:
            for item, top in ROW_TOPS.items():
                if top <= point.y < top + 20 and item in BEFORE:
                    self.screen = f"dialog:{BEFORE[item]}"
        elif screen.startswith("dialog:") and point.x > 1080 and point.y < 90:
            self.screen = "forge"
        elif screen.startswith("dialog:") and 830 < point.x < 1120 and point.y > 610:
            name = screen.split(":")[1]
            if self.confirm_works and name in AFTER:
                self.screen = f"dialog:{AFTER[name]}"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
