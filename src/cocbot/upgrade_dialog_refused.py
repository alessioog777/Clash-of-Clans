"""The windows a menu row may open that are no upgrade dialog, and the rows given up.

Measured on 25.12. (town hall 19): "Supercharge Monolith to Charge 1?" (a building at its
last level; its green confirm pays) and "Firecracker Tower (Locked)" (its green "Go" leads
elsewhere). Neither title has "to Level", so the classifier calls both ``unknown``.
``refused_x`` recognises them by two things at once, each at its place: the red X of the
upgrade dialog and the word "Supercharge" or "(Locked)" in the title line. Anything else
is no such window (None): a screen never seen is not touched. Only that X is ever tapped.

``DialogMisses`` counts, for the chooser, the rows whose dialog was refused: such a window
or an upgrade dialog that failed a check.
"""

import logging

import cv2

from cocbot.geometry import Frame, Point, Region
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import TITLE_BAND
from cocbot.upgrade_vision import TEXT_MAX_DIFF, TEXT_MIN_SCORE, template
from cocbot.vision import match_in_region

log = logging.getLogger("cocbot.upgrade")

# The X of the upgrade dialog, searched where config/screens.toml searches it.
X_TEMPLATE, X_AREA = "upgrade/dialog_close_x.png", Region(1075, 22, 72, 72)
# The word of the title -> what the window is called in the log.
TITLES = {
    "upgrade/title_supercharge_en.png": "supercharge",
    "upgrade/title_locked_en.png": "locked",
}
# So often a row may open a window that is not its dialog. Three aborts in a row end the
# menu for the run: another row gets the third call.
MAX_DIALOG_MISSES = 2


def _place(frame: Frame, name: str, region: Region) -> Point | None:
    """The middle of the template ``name`` where it stands in ``region``."""
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    height, width = tpl.image.shape[:2]
    at = match.location
    patch = frame[at.y : at.y + height, at.x : at.x + width]
    if match.score < TEXT_MIN_SCORE or cv2.absdiff(patch, tpl.image).mean() > TEXT_MAX_DIFF:
        return None
    return Point(at.x + width // 2, at.y + height // 2)


def refused_window(frame: Frame) -> str:
    """ "supercharge" or "locked" when ``frame`` shows such a window, else ""."""
    if _place(frame, X_TEMPLATE, X_AREA) is None:
        return ""
    found = (kind for name, kind in TITLES.items() if _place(frame, name, TITLE_BAND))
    return next(found, "")


def refused_x(frame: Frame) -> Point | None:
    """The red X of such a window (see the module); None on every other frame."""
    return _place(frame, X_TEMPLATE, X_AREA) if refused_window(frame) else None


class DialogMisses:
    """The refused dialogs of one run (mixed into ``PriorityChooser``)."""

    def __init__(self) -> None:
        self._dialog_misses: list[tuple[str, int | None]] = []
        # A dialog was refused, and no building or hero was bought since.
        self.dialogs_failing = False

    def refuse_row(self, item: str, level: int | None) -> None:
        """``item``'s row to ``level`` opened a dialog that was refused."""
        self.dialogs_failing = True
        self._dialog_misses.append((item, level))
        if self._dialog_misses.count((item, level)) == MAX_DIALOG_MISSES:
            log.warning(
                format_event("menu_row_given_up", item=item, level=level or "-")
                + f" - its dialog was refused {MAX_DIALOG_MISSES} times, not tried again"
            )

    def row_bought(self, item: str) -> None:
        """``item`` was bought: its earlier misses no longer count."""
        self.dialogs_failing = False
        self._dialog_misses = [miss for miss in self._dialog_misses if miss[0] != item]

    def given_up(self, item: str, level: int | None) -> bool:
        return self._dialog_misses.count((item, level)) >= MAX_DIALOG_MISSES
