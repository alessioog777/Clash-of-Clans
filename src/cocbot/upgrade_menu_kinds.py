"""The static table of the ``MenuTapper``'s input kinds: where each may go. Pure data.

``KINDS``: the screen each kind is sent on and the bands its point must lie in;
``MENU_BUDGETS``: the inputs of each kind one call (or one wall round of a call,
``WALL_ROUND_KINDS``) may send. ``upgrade_menu_tap.check_menu_point`` applies them.

The wall-ring kinds (``wall_ring``: the blue ring button of a wall's bar; ``ring_confirm``:
the blue "Confirm Wall Ring" of the wall dialog; ``ring_use``: the blue "1 [ring]" of
"Upgrade Wall! Use 1x Wall Ring to upgrade this Wall?") were measured on the live frames
of 21.12. (``captures/en/wall``: 151956 wall12_bar, 152011 ring_after_tap, 152023
ring_after_confirm, rings/r0..r16).

The kinds of a whole row of walls (``upgrade_menu_wall_row``, ``captures/en/more``
20261222-153841 wsel .. 153913 wbuy): ``wall_select_row`` ("Select Row" on the bar of one
wall), ``wall_row_buy`` (the two beige "Upgrade" of the row's bar), ``wall_row_okay`` and
``wall_row_cancel`` (the window "Upgrade Walls", no screen of its own), ``wall_reselect``
(a wall row of the list again). "Rotate Row" and "Upgrade More" lie in no band.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from cocbot.geometry import Point, Region
from cocbot.state import Screen
from cocbot.upgrade_layout import CONFIRM_AREA, DIALOG_X_POINT
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP
from cocbot.upgrade_menu_points import (
    FACE_BOX,
    MENU_X_POINT,
    NAME_COLUMN,
    NOTICE_NO_POINT,
    PLACE_AREA,
    RING_BAND,
    RING_CONFIRM_POINT,
    RING_USE_POINT,
    ROW_BUY_BANDS,
    ROW_CANCEL_POINT,
    ROW_OKAY_POINT,
    SELECT_ROW_POINT,
    TH_BLOCKED_X_POINT,
    WALL_BAR_BAND,
    X_TOLERANCE,
)


def _around(point: Point, slack: int = X_TOLERANCE) -> Region:
    return Region(point.x - slack, point.y - slack, 2 * slack + 1, 2 * slack + 1)


@dataclass(frozen=True)
class KindRule:
    """Where an input of one kind may go: the screen it is sent on, its bands."""

    screen: Screen
    bands: tuple[Region, ...]


# The list band of the name column: entries and swipes.
NAME_BAND = Region(
    NAME_COLUMN[0], LIST_TOP, NAME_COLUMN[1] - NAME_COLUMN[0], LIST_BOTTOM - LIST_TOP
)
KINDS: Mapping[str, KindRule] = {
    "menu_open": KindRule(Screen.VILLAGE, (FACE_BOX,)),
    "menu_page": KindRule(Screen.BUILDER_MENU, (NAME_BAND,)),
    "menu_entry": KindRule(Screen.BUILDER_MENU, (NAME_BAND,)),
    "menu_x": KindRule(Screen.BUILDER_MENU, (_around(MENU_X_POINT),)),
    "confirm": KindRule(Screen.UPGRADE_DIALOG, (CONFIRM_AREA,)),
    "dialog_x": KindRule(Screen.UPGRADE_DIALOG, (_around(DIALOG_X_POINT),)),
    # A "Supercharge" or "(Locked)" window: no screen of its own (``upgrade_dialog_refused``).
    "refused_x": KindRule(Screen.UNKNOWN, (_around(DIALOG_X_POINT),)),
    "th_x": KindRule(Screen.TH_BLOCKED, (_around(TH_BLOCKED_X_POINT),)),
    "notice_no": KindRule(Screen.NOTIFICATION_POPUP, (_around(NOTICE_NO_POINT),)),
    "place_confirm": KindRule(Screen.PLACEMENT, (PLACE_AREA,)),
    "place_cancel": KindRule(Screen.PLACEMENT, (PLACE_AREA,)),
    "wall_bar": KindRule(Screen.BUILDER_MENU, (WALL_BAR_BAND,)),
    "wall_ring": KindRule(Screen.BUILDER_MENU, (RING_BAND,)),
    "ring_confirm": KindRule(Screen.UPGRADE_DIALOG, (_around(RING_CONFIRM_POINT),)),
    # The small "Upgrade Wall!" window over the menu: no screen of its own (unknown).
    "ring_use": KindRule(Screen.UNKNOWN, (_around(RING_USE_POINT),)),
    "wall_select_row": KindRule(Screen.BUILDER_MENU, (_around(SELECT_ROW_POINT),)),
    "wall_row_buy": KindRule(Screen.BUILDER_MENU, ROW_BUY_BANDS),
    "wall_row_okay": KindRule(Screen.UNKNOWN, (_around(ROW_OKAY_POINT),)),
    "wall_row_cancel": KindRule(Screen.UNKNOWN, (_around(ROW_CANCEL_POINT),)),
    "wall_reselect": KindRule(Screen.BUILDER_MENU, (NAME_BAND,)),
}
# The menu or a window opened from it: nothing left of the panel is tapped.
MENU_SCREENS = frozenset({Screen.BUILDER_MENU, Screen.UPGRADE_DIALOG, Screen.TH_BLOCKED})
# Inputs of each kind one call may send, and of all kinds together. Code, not config.
MENU_BUDGETS: Mapping[str, int] = {
    "menu_open": 1,
    # 14 pages (``upgrade_menu_flow.PAGE_BUDGET``) are 13 swipes down, and the chosen row
    # may lie on the first of them: 13 back. (Live 22.12.: nine down.)
    "menu_page": 26,
    "menu_entry": 1,
    "menu_x": 1,
    "confirm": 1,
    # Two that a swipe taken for a tap has opened (live 28.12.), and one at the end.
    "dialog_x": 3,
    "refused_x": 1,
    "th_x": 1,
    # A swallowed tap, or the question once more in a long call.
    "notice_no": 3,
    "place_confirm": 1,
    "place_cancel": 1,
    "wall_bar": 1,
    "wall_ring": 1,
    "ring_confirm": 1,
    "ring_use": 1,
    "wall_select_row": 1,
    "wall_row_buy": 1,
    "wall_row_okay": 1,
    "wall_row_cancel": 1,
    # Another wall row, then the row itself.
    "wall_reselect": 2,
}
# The open, every swipe, the longest wall round (the entry and a ring's three: wall_ring,
# ring_confirm, ring_use), three X to close dialogs and "Not now": 1 + 26 + 4 + 3 + 3.
MENU_MAX_INPUTS = 37
# The kinds of one wall bought (or one ring used) in a call: each further wall round
# (``MenuTapper.next_round``) has them again, and WALL_ROUND_INPUTS more inputs.
ROW_KINDS = ("wall_select_row", "wall_row_buy", "wall_row_okay", "wall_row_cancel")
WALL_ROUND_KINDS = (
    "menu_entry", "wall_bar", "confirm", "wall_ring", "ring_confirm", "ring_use",
    *ROW_KINDS, "wall_reselect",
)  # fmt: skip
WALL_ROUND_INPUTS = 4
# What "Select Row" adds to the inputs of the call (it is sent once per round at most):
# itself, the row's button, "Okay" or "Cancel", two taps back to one wall.
ROW_INPUTS = 5
# After the purchase of a row the list jumps to its top (live 22.12.): the walls are paged
# to again (``MenuTapper.more_pages``), each time with as many swipes as one read of the
# list may take (13 of PAGE_BUDGET 14), at most MAX_RETURNS times in a call. Pages that do not
# move are swallowed swipes (live 22.12., run 93) or the list's end: after RETURN_STILLS in a
# row it is the end.
RETURN_PAGES = 13
RETURN_STILLS = 4
MAX_RETURNS = 5
# The most wall rounds of one call (``walls_max_per_call`` is at most 50).
MAX_WALL_ROUNDS = 60
# A row found again on frame B must lie this close to where frame A found it.
ROW_SAME_PX = 3
