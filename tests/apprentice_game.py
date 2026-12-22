"""An offline game for the Builder's Apprentice, rebuilt from committed crops (no names).

The crops (``tests/data/apprentice``) are cut from the English captures of 22.12.
(``captures/en/lab``) at their place in the 1200x750 frame and were checked by eye: no
player name is in any of them.

- ``label_available`` / ``label_unlock``: Region(660, 240, 144, 48) of 031843 v0 and of
  024414 forge2 (his label beside the open menu, his face; the other face);
- ``title``: Region(330, 25, 815, 67) of 032017 appr (title and red X of his dialog);
- ``list_ready`` / ``list_job``: Region(560, 240, 565, 355) of 032017 appr (the rows with
  "Assign") and of 032113 appr3 ("Job in progress");
- ``bottom_ready`` / ``bottom_time_left``: Region(555, 600, 585, 105) of appr and appr3
  (the gem button "Upgrade 750" and "Ready to work!" / "Time left:");
- ``popup_top`` / ``popup_confirm``: Region(340, 118, 600, 64) and Region(455, 510, 295,
  110) of 032051 appr2 ("Speed up the Archer Tower?" with its X; "Confirm").

``ApprenticeGame`` serves the frame of its state and changes state on the taps the game
would react to: the builder face opens the menu (``menu_game``'s frames), his face his
dialog, "Assign" the popup, "Confirm" the job, each X closes its window.

Faults on request: grey "Assign" buttons (``grey_assign``), a crop that lies elsewhere on
every second screenshot (``wander``: the place in ``AT``), an "Assign" that gives him the
job without a popup (``assign_direct``).
"""

from dataclasses import dataclass, field

import cv2
import frames
import menu_frames as mf
import numpy as np
import upgrade_rig as ur

from cocbot.apprentice_vision import AREAS, ASSIGN_AREA, GEM_BUTTON
from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_menu_points import MENU_X_POINT, OPEN_POINT

AT = {
    "label": Point(660, 240),
    "title": Point(330, 25),
    "list": Point(560, 240),
    "bottom": Point(555, 600),
    "popup_top": Point(340, 118),
    "popup_confirm": Point(455, 510),
}
# The buttons as the captures show them (centres).
DIALOG_X = Point(1110, 57)
POPUP_X = Point(900, 150)
CONFIRM = Point(601, 565)
# How far a wandering crop lies from its place.
WANDER = Point(6, 4)
# The rows of list_ready: the y of each "Assign" and the minutes of its timer.
ROWS = ((310, 1074), (381, 735), (451, 384), (523, 341))


def crop(name: str) -> Frame:
    return frames.data(f"apprentice/{name}.png")


def put(frame: Frame, name: str, place: str) -> Frame:
    frames.put(frame, crop(name), AT[place])
    return frame


def home() -> Frame:
    frame = ur.home(gold=None)
    frames.put(frame, frames.data("menu/face_c1_village.png"), mf.FACE_AT)
    return frame


def menu(label: str = "available") -> Frame:
    return put(mf.menu_frame(), f"label_{label}", "label")


def dialog(job: bool = False) -> Frame:
    frame = np.full((750, 1200, 3), 64, np.uint8)
    frame[::7, ::5] = (80, 72, 70)
    put(frame, "title", "title")
    put(frame, "list_job" if job else "list_ready", "list")
    return put(frame, "bottom_time_left" if job else "bottom_ready", "bottom")


def popup() -> Frame:
    frame = dialog() // 2  # the game dims his dialog under the popup
    put(frame, "popup_top", "popup_top")
    return put(frame, "popup_confirm", "popup_confirm")


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def _near(point: Point, target: Point, slack: int = 12) -> bool:
    return abs(point.x - target.x) <= slack and abs(point.y - target.y) <= slack


@dataclass
class ApprenticeGame:
    state: str = "home"
    label: str = "available"
    # His dialog reads "Time left:" (a job in progress) instead of "Ready to work!".
    busy: bool = False
    # "Assign" opens the popup; "Confirm" starts the job.
    popup_opens: bool = True
    confirm_works: bool = True
    # A dry-run device: taps are logged, not sent (``device.sends_input``).
    dry_run: bool = False
    grey_assign: bool = False
    wander: str = ""
    assign_direct: bool = False
    assigned_y: int | None = None
    actions: list[tuple] = field(default_factory=list)
    strays: list[Point] = field(default_factory=list)
    size = frames.SIZE

    def frame(self) -> Frame:
        if self.state == "home":
            return home()
        if self.state == "menu":
            return menu(self.label)
        if self.state == "dialog":
            return dialog(job=self.busy)
        if self.state == "popup":
            return popup()
        return dialog(job=True)  # "working"

    def _faulty(self, frame: Frame) -> Frame:
        if self.grey_assign and self.state == "dialog":
            area = ASSIGN_AREA.crop(frame)
            grey = cv2.cvtColor(np.ascontiguousarray(area), cv2.COLOR_BGR2GRAY)
            area[:] = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)
        shots = sum(1 for a in self.actions if a[0] == "screenshot")
        shown = {"label": "menu", "popup_confirm": "popup"}
        if self.wander and shots % 2 == 0 and self.state == shown[self.wander]:
            name = f"label_{self.label}" if self.wander == "label" else self.wander
            at = AT[self.wander]
            frames.put(frame, crop(name), Point(at.x + WANDER.x, at.y + WANDER.y))
        return frame

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self._faulty(self.frame())

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        if self.dry_run:
            return
        state = self.state
        if _inside(point, GEM_BUTTON):
            self.strays.append(point)
        elif state == "home" and point == OPEN_POINT:
            self.state = "menu"
        elif state == "menu" and _near(point, MENU_X_POINT, 10):
            self.state = "home"
        elif state == "menu" and self.label == "available" and _inside(point, AREAS["face"]):
            self.state = "dialog"
        elif state == "dialog" and not self.busy and _inside(point, ASSIGN_AREA):
            self.assigned_y = point.y
            if self.assign_direct:
                self.state = "working"
            else:
                self.state = "popup" if self.popup_opens else state
        elif state == "popup" and _near(point, POPUP_X):
            self.state = "dialog"
        elif state == "popup" and _inside(point, AREAS["confirm"]):
            self.state = "working" if self.confirm_works else state
        elif state in ("dialog", "working") and _near(point, DIALOG_X):
            self.state = "menu"
        else:
            self.strays.append(point)

    @property
    def taps(self) -> list[Point]:
        return [a[1] for a in self.actions if a[0] == "tap"]
