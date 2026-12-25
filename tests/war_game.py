"""An offline game with the clan war, for the tests of ``cocbot war``.

The screens are drawn from the small crops of ``tests/data/war`` (no player, no clan name)
on a flat map with a soft pattern. ``WarGame`` is the device: it answers the taps as the game
does and fails the test on a tap that must never happen.
"""

from dataclasses import dataclass, field
from functools import cache

import cv2
import numpy as np
import upgrade_rig
from fakes import FakeClock
from frames import SIZE, data, lost_frame, put, template

from cocbot.geometry import Frame, Point, Region

NUMBER_AT = {
    1: Point(401, 216),
    2: Point(694, 255),
    3: Point(822, 412),
    4: Point(686, 568),
    5: Point(437, 680),
}
# The top left corner of the crop with three stars, by base.
STARS_AT = {n: Point(at.x + off, at.y - 36) for n, at, off in (
    (1, Point(398, 216), 0),
    (2, Point(704, 255), 0),
    (3, Point(824, 412), 0),
    (4, Point(673, 568), 0),
    (5, Point(444, 680), 0),
)}  # fmt: skip
STAR_OFF = (Point(4, 9), Point(29, 4), Point(56, 9))
ENDED = {1: 3, 2: 3, 3: 2, 4: 3, 5: 3}
WAR_BUTTON = Region(17, 440, 87, 64)
HOME = Region(15, 624, 115, 115)
ARROW = Region(1075, 330, 83, 95)
VIEW_MAP = Region(525, 631, 150, 64)
CLOSE = Region(1037, 63, 43, 43)


def war(name: str) -> Frame:
    return data(f"war/{name}.png")


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def ground(color: tuple[int, int, int]) -> Frame:
    rng = np.random.default_rng(24)
    noise = rng.integers(-10, 11, (SIZE.height // 6, SIZE.width // 6, 1)).astype(np.float32)
    soft = cv2.resize(noise, (SIZE.width, SIZE.height), interpolation=cv2.INTER_CUBIC)
    return np.clip(np.array(color, np.float32) + soft[:, :, None], 0, 255).astype(np.uint8)


def draw_stars(frame: Frame, number: int, stars: int) -> None:
    at = STARS_AT[number]
    if stars >= 2:
        put(frame, war(f"stars_{stars}"), at)
        return
    for i, off in enumerate(STAR_OFF):
        name = "star_full" if i < stars else "star_empty"
        put(frame, template(f"war/{name}.png"), Point(at.x + off.x, at.y + off.y))


@cache
def _map(enemy: bool, header: str, stars: tuple[tuple[int, int], ...]) -> Frame:
    frame = ground((95, 125, 145) if enemy else (130, 180, 205))
    put(frame, war("return_home"), Point(13, 620))
    put(frame, war("war_details"), Point(1068, 623))
    put(frame, war("arrow_home" if enemy else "arrow_enemy"), Point(1072, 327))
    if header == "ended":
        put(frame, war("header_ended"), Point(500, 98))
    elif header == "preparation":
        put(frame, war("header_preparation"), Point(515, 74))
    elif header == "no_spectator":
        put(frame, war("header_preparation")[:62], Point(515, 74))
    elif header in ("battle", "battle_no_spectator"):
        crop = war("header_battle" if enemy else "header_battle_own")
        put(frame, crop if header == "battle" else crop[:62], Point(515, 74))
        put(frame, war("stars_total_0"), Point(480, 70))
    if enemy:
        for number, at in NUMBER_AT.items():
            put(frame, war(f"number_{number}"), at)
        for number, count in stars:
            draw_stars(frame, number, count)
    return frame


def map_frame(enemy: bool, header: str = "ended", stars: dict[int, int] | None = None) -> Frame:
    """``header``: ended, preparation, no_spectator, battle, battle_no_spectator or another
    word (nothing is written)."""
    if stars is None:
        stars = ENDED if header == "ended" else {}
    return _map(enemy, header, tuple(sorted(stars.items()))).copy()


def dimmed(frame: Frame) -> Frame:
    return (frame // 2).astype(np.uint8)


def results_frame() -> Frame:
    frame = dimmed(map_frame(False, "other"))
    put(frame, war("return_home"), Point(13, 620))
    put(frame, war("results_line"), Point(540, 245))
    put(frame, war("results_buttons"), Point(525, 628))
    return frame


def details_frame() -> Frame:
    frame = dimmed(map_frame(False))
    frame[45:705, 105:1097] = (80, 85, 90)
    put(frame, war("details_tabs"), Point(301, 56))
    put(frame, war("details_x"), Point(1034, 60))
    return frame


@cache
def village(button: bool = True) -> Frame:
    frame = upgrade_rig.home(view="zr").copy()
    if button:
        put(frame, war("war_button"), Point(15, 432))
    return frame


@dataclass
class WarGame:
    """``place``: village, results, own, enemy, details, popup or strange."""

    place: str = "village"
    header: str = "ended"
    button: bool = True
    # What goes wrong: "strange" (the war button leads to an unknown screen), "no_home"
    # (Return Home does nothing), "no_arrow", "popup" (instead of the enemy map).
    fault: str = ""
    # A popup goes away after this time.
    popup_s: float = 1e9
    # So many taps are swallowed first.
    deaf: int = 0
    # The first taps take effect only after these times, wherever the game is by then.
    delays: tuple[float, ...] = ()
    # The first "Return Home" freezes the game so long; what is tapped meanwhile waits.
    freeze_s: float = 0.0
    waiting: list[tuple[float, Point]] = field(default_factory=list)
    popup_since: float = 0.0
    clock: FakeClock = field(default_factory=FakeClock)
    taps: list[Point] = field(default_factory=list)
    looks: int = 0
    size = SIZE

    def screenshot(self) -> Frame:
        self.looks += 1
        self._catch_up()
        if self.place == "village":
            return village(self.button).copy()
        if self.place == "results":
            return results_frame()
        if self.place == "details":
            return details_frame()
        if self.place == "popup":
            return lost_frame()
        if self.place == "strange":
            frame = ground((90, 90, 90))
            put(frame, war("return_home"), Point(13, 620))
            return frame
        if self.place == "battle":
            return ground((90, 90, 90))
        return map_frame(self.place == "enemy", self.header)

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        late = self.delays[len(self.taps) - 1] if len(self.taps) <= len(self.delays) else 0.0
        if self.freeze_s and not self.waiting and self.place != "village" and inside(point, HOME):
            late = self.freeze_s
        if self.waiting and self.freeze_s:
            late = self.waiting[0][0] - self.clock()
        if late:
            self.waiting.append((self.clock() + late, point))
            return
        there = self._leads_to(point)
        if self.deaf > 0:
            self.deaf -= 1
        elif there:
            self._go(there)

    def _go(self, there: str) -> None:
        self.place = there
        self.popup_since = self.clock()

    def _catch_up(self) -> None:
        """The taps whose time has come, and the end of a popup."""
        due = [point for at, point in self.waiting if at <= self.clock()]
        self.waiting = [entry for entry in self.waiting if entry[0] > self.clock()]
        for point in due:
            if self.place == "village" and inside(point, HOME):
                self._go("battle")
            else:
                self._go(self._leads_to(point) or self.place)
        if self.place == "popup" and self.clock() >= self.popup_since + self.popup_s:
            self._go("enemy")

    def _leads_to(self, point: Point) -> str:
        """Where the tap leads; a tap on anything but the six buttons fails the test."""
        first = "results" if self.header == "ended" else "own"
        if self.place == "village":
            assert inside(point, WAR_BUTTON), f"village: tapped {point}"
            return "strange" if self.fault == "strange" else first
        if self.place == "details":
            assert inside(point, CLOSE), f"details: tapped {point}"
            return "own"
        if inside(point, HOME):
            return "" if self.fault == "no_home" else "village"
        if self.place == "results":
            assert inside(point, VIEW_MAP), f"results: tapped {point}"
            return "own"
        assert self.place in ("own", "enemy") and inside(point, ARROW), f"{self.place}: {point}"
        if self.fault == "no_arrow":
            return ""
        if self.fault == "popup":
            return "popup"
        return "enemy" if self.place == "own" else "own"

    def swipe(self, *_: object) -> None:
        raise AssertionError("the look at the war never swipes")

    def wheel(self, *_: object) -> None:
        raise AssertionError("the look at the war never turns the wheel")
