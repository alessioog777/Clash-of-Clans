"""The offline night battle with other troops: every card shows a troop by its name, and the
window "Change Troops" changes it.

The faces are those of the window in ``change_troops.jpg``, put on the cards of the bar; the
background of a card on the field is made green, that of a used one grey, as in the game.
"""

from dataclasses import dataclass, field

import cv2
import numpy as np
from night_battle_game import CHANGE_AT, BattleGame, fight
from night_game import inside

from cocbot.geometry import Frame, Point, Region
from cocbot.night_cards import CARD_POINTS
from cocbot.night_config import TROOP_NAMES
from cocbot.night_layout import TROOP_SWAPS

GIANTS = {3, 6}
USUAL = tuple("boxer_giant" if slot in GIANTS else "night_witch" for slot in range(1, 7))
CARTS = ("cannon_cart", "cannon_cart", "boxer_giant", "cannon_cart", "cannon_cart", "boxer_giant")
# "Boost Army" and "Boost Heroes": gems or potions.
BOOSTS = (Region(150, 533, 185, 57), Region(345, 538, 174, 46))
WINDOW = Region(171, 455, 1029, 160)
FIRST_CARD, CARD_STEP = 186, 84
# The first and the last row of a face, in the window's picture and in the bar.
FACE_AT, FACE_H, BAR_FACE_Y = 73, 78, 657


def face(name: str, state: str = "hand") -> Frame:
    x = FIRST_CARD + CARD_STEP * TROOP_NAMES.index(name)
    image = fight("change_troops.jpg")[FACE_AT : FACE_AT + FACE_H, x : x + 76].copy()
    if state in ("hand", "left"):
        return image
    if state == "dead":
        return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    blue, green, red = np.moveaxis(image.astype(int), 2, 0)
    free = (blue >= 180) & (blue - red >= 70) & (blue - green >= 30) & (blue - green <= 85)
    image[free] = (62, 190, 139) if state == "field" else (150, 150, 150)
    return image


def draw_troop(frame: Frame, slot: int, name: str, state: str) -> None:
    x = CARD_POINTS[slot].x - 40
    frame[BAR_FACE_Y : BAR_FACE_Y + FACE_H, x : x + 76] = face(name, state)


def draw_life(frame: Frame, slot: int) -> None:
    """The life bar over the face of a survivor, in the hand for the second stage."""
    x = CARD_POINTS[slot].x - 40
    bar = fight("second_eight.png")[664:677, CARD_POINTS[1].x - 35 : CARD_POINTS[1].x + 27]
    frame[664:677, x + 5 : x + 67] = bar


@dataclass
class TroopsGame(BattleGame):
    squads: int = 6
    army: dict[int, str] = field(default_factory=lambda: dict(enumerate(USUAL, 1)))
    # "no_window", "stays", "wrong" (takes another troop), "slow" (each picture takes 3 s),
    # "flash" (the window is there on one picture only), "moves" (it never stands still).
    fault: str = ""
    # Seconds until the window closes after a troop was taken, and one that is not in it.
    closes_after: float = 0.0
    missing: str = ""
    closing: float | None = None
    # Seconds from the tap on the green button to the window, and the card it then comes for.
    opens_after: float = 0.0
    opening: tuple[float, int] | None = None
    pictures: int = 0
    # A mortar has nothing in its reach any more after so many seconds; 0: never.
    idle_after: float = 0.0
    mortars: dict[int, float] = field(default_factory=dict)
    # (slot, troop) of every change, and every tap.
    taken: list[tuple[int, str]] = field(default_factory=list)
    taps: list[Point] = field(default_factory=list)

    def _open_late(self) -> None:
        if self.opening is not None and self.clock() >= self.opening[0]:
            if self.began is None:
                self.changing = self.opening[1]
            self.opening = None

    def screenshot(self) -> Frame:
        self._open_late()
        self.pictures += 1
        if self.fault == "slow" and self.began is None:
            self.clock.sleep(3.0)
        if self.closing is not None and self.clock() >= self.closing:
            self.changing = self.closing = None
        changing, self.changing = self.changing, None
        frame = super().screenshot()
        self.changing = changing
        if self.place != "fight":
            return frame
        for slot, state in self.cards.items():
            if slot in self.army and state:
                draw_troop(frame, slot, self.army[slot], state)
                if state == "hand" and self.stage == 2:
                    draw_life(frame, slot)
                since = self.mortars.get(slot)
                if state == "field" and since is not None and self.clock() >= since:
                    x = CARD_POINTS[slot].x - 40
                    frame[660:732, x : x + 72] = fight("cards_idle.png")[54:126, 108:180]
                if self.began is None and self.stage == 1:
                    button = fight("swap_button.png")
                    x = CARD_POINTS[slot].x - 7
                    frame[704:736, x : x + 48] = button
        if changing is not None:
            frame = (frame * 0.5).astype(np.uint8)
            window = fight("change_troops.jpg").copy()
            if self.missing:
                x = FIRST_CARD + CARD_STEP * TROOP_NAMES.index(self.missing)
                window[FACE_AT : FACE_AT + FACE_H, x : x + 76] = (220, 165, 110)
            if self.fault == "moves":
                window = np.roll(window, 12 * (self.pictures % 2), axis=1)
            frame[CHANGE_AT : CHANGE_AT + 180, 165:] = window[:180, 165:]
            if self.fault == "flash":
                self.changing = None
        return frame

    def tap(self, point: Point) -> None:
        self._open_late()
        self.taps.append(point)
        waits = self.began is None and self.stage == 1
        assert not (waits and any(inside(point, never) for never in BOOSTS)), point
        slot = self.changing
        super().tap(point)
        if slot is None and self.changing is not None and self.fault == "no_window":
            self.changing = None
        if slot is None and self.changing is not None and self.opens_after:
            self.opening = self.clock() + self.opens_after, self.changing
            self.changing = None
        # A cannon cart may change its mode again and again.
        used = self.log[-1]
        if used[1] == "ability" and self.army.get(used[2]) == "cannon_cart":
            self.cards[used[2]] = "field"
            if self.idle_after and self.mortars.pop(used[2], None) is None:
                self.mortars[used[2]] = self.clock() + self.idle_after

    def _change(self, point: Point) -> None:
        if not inside(point, WINDOW):
            super()._change(point)
            self.closing = None
            return
        index, beside = divmod(point.x - FIRST_CARD, CARD_STEP)
        assert self.closing is None, "a second tap while the window closes"
        assert beside < 76 and CHANGE_AT + 52 <= point.y < 533, f"{point} is on no card"
        name = TROOP_NAMES[index]
        self.taken.append((self.changing, name))
        if self.fault == "stays":
            return
        self.army[self.changing] = "bomber" if self.fault == "wrong" else name
        self.closing = self.clock() + self.closes_after

    def swaps(self) -> list[int]:
        """The slots whose green button was tapped."""
        return [
            slot
            for point in self.taps
            for slot, button in enumerate(TROOP_SWAPS, 1)
            if inside(point, button)
        ]
