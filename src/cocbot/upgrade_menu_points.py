"""Where the builder-menu feature may look and tap, around the menu. Pure data, no logic.

The screens next to the menu (the placement of a new building, the "Upgrade Locked" popup
of the town hall), the HUD while the menu is open, the one point that opens
the menu and every point and band the ``MenuTapper`` may use. Everything that keeps a tap
away from gems, shops and magic items is a constant here, not configuration. Measured on
the captures of 16.12. (``*_s5x_*``) and 17.12. (``captures/menu/*_c1_*`` .. ``*_c10_*``)
at 1200x750, and checked again on the English captures of 18.12. (``captures/en``).
"""

from collections.abc import Mapping

from cocbot.geometry import Point, Region
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, PANEL

# -- The HUD while the menu is open ------------------------------------------------------
# Every counter row (digits and icon) moves left by exactly this much (c1, c4, c5, c6, c9,
# s5x_03..07, 16 and 18 all read 396 px; the village layout reads none of them).
MENU_COUNTER_DX = -396

# Left of the panel while the menu is open (c1, c9): never tapped. Only a wall's bar
# (wall_bar) may be tapped left of the panel at all; these keep it off the rest.
MENU_HUD_FORBIDDEN: Mapping[str, Region] = {
    "counters_and_plus": Region(540, 10, 268, 215),
    "apprentice_bubble": Region(660, 235, 148, 55),
    "edit_layout": Region(710, 580, 98, 80),
    "box_and_shop": Region(620, 665, 188, 85),
    # A selected wall's bar (c9, e07): "Info", "Select Row", "Upgrade More" above, the
    # blue "wall ring" button right of the two beige "Upgrade" (its body 466..550 on e07
    # and on 21.12. 151956). Only the ``wall_ring`` kind may tap it.
    "bar_upper_row": Region(240, 530, 320, 77),
    "wall_ring": Region(466, 605, 92, 105),
}
# The two beige "Upgrade" (gold, elixir) of a selected wall's bar while the menu is open:
# the only band left of the panel that is ever tapped besides the ring. With rings owned
# they lie at x 296 and 403 (c9, e07); without any ring the bar has no ring button and they
# move right to x 350 and 456 (live 21.12., 152914 w10_bar). The Hero Hall's bar puts
# its blue "Boost Builders" at (305..390, 615..700) inside this band (e06): only the
# content checks of the wall bar (a wall banner, beige bodies, no blue) keep a tap off it.
WALL_BAR_BAND = Region(248, 612, 218, 90)
# The blue ring button of a wall's bar (centre about (507, 657) on 151956 and r0..r16).
RING_BAND = Region(472, 618, 72, 80)
# The blue "Confirm Wall Ring" of the wall dialog opened by the ring button (152011).
RING_CONFIRM_POINT = Point(855, 652)
# "Upgrade Wall! Use 1x Wall Ring to upgrade this Wall?": its blue "1 [ring]" button and
# its red X (152023, r0..r16 use).
RING_USE_POINT = Point(597, 456)
RING_USE_FORBIDDEN: Mapping[str, Region] = {"close_x": Region(795, 222, 65, 62)}
# "Select Row" on the bar of one wall (live 22.12., 153841 wsel: its body 359..446 by
# 531..617) and the two beige buttons of the bar of a selected row (153854 wrow: bodies
# 360..446 and 466..552 by 567..651), tapped on their lower half. "Rotate Row" lies left of
# them (252..337), "Upgrade More" of the one-wall bar above them (464..551 by 531..617).
SELECT_ROW_POINT = Point(402, 561)
ROW_BUY_BANDS = (Region(385, 618, 38, 24), Region(491, 618, 38, 24))
# "Upgrade Walls: Do you really want ...": "Okay" and "Cancel" (153913 wbuy).
ROW_OKAY_POINT = Point(720, 465)
ROW_CANCEL_POINT = Point(478, 465)
ROW_DIALOG_FORBIDDEN: Mapping[str, Mapping[str, Region]] = {
    "wall_row_okay": {"cancel": Region(372, 415, 212, 100)},
    "wall_row_cancel": {"okay": Region(616, 415, 210, 100)},
}

# -- Opening the menu (village, nothing selected) ----------------------------------------
# The builder face above "4/5". "Build" right below it is the shop and never the open point.
OPEN_POINT = Point(1097, 584)
FACE_TEMPLATE = "menu/builder_face.png"
# The goblin of an event stands there instead while he is free (1.1.2027).
GOBLIN_TEMPLATE = "menu/goblin_face.png"
# Where the face template is searched, and the box its match must lie in.
FACE_AREA = Region(1079, 565, 42, 40)
FACE_BOX = Region(1084, 568, 28, 32)
# The apprentice face and "1/1" right of it: never tapped, the open point keeps away.
APPRENTICE = Region(1130, 555, 70, 65)
APPRENTICE_CLEARANCE = 25

# -- The open menu -------------------------------------------------------------------------
MENU_X_POINT = Point(1173, 27)
MENU_X_TEMPLATE = "menu/close_x.png"
MENU_X_AREA = Region(1150, 3, 50, 48)
# A located X must lie this close to its measured point.
X_TOLERANCE = 10
# Inside the panel: never tapped while the menu is shown.
PANEL_FORBIDDEN: Mapping[str, Region] = {
    "filter": Region(826, 6, 46, 40),
    "title": Region(872, 0, 270, LIST_TOP),
    "tabs": Region(PANEL.x, LIST_BOTTOM, PANEL.w, 750 - LIST_BOTTOM),
    # Prices, resource icons, times (and gem or boost buttons of a busy row).
    "price_column": Region(1085, LIST_TOP, 115, LIST_BOTTOM - LIST_TOP),
    # The building's icon and its level badge.
    "icon_column": Region(PANEL.x, LIST_TOP, 61, LIST_BOTTOM - LIST_TOP),
}
# The name column: the only part of a row the list taps (entries and swipes) use.
NAME_COLUMN = (900, 1000)
# An entry is tapped on the name text: x ENTRY_X, y = row top + ENTRY_TAP_DY, which must
# lie in row top + ENTRY_DY.
ENTRY_X = 940
ENTRY_TAP_DY = 18
ENTRY_DY = (10, 28)
# A row is tapped only when its whole box keeps this margin to both list edges.
ENTRY_MARGIN = 10
# The "i" of a "New" row (lower half, left of "New"), relative to the row: x, dy, w, h.
NEW_INFO_BOX = (874, 24, 24, 30)
# Paging: one swipe moves the list by about 260 px (210 on the low path below). Forward
# shows rows further down. The path 336..596 keeps off the two "New" rows of the English
# top page (265..322 on e01 p1, below the shorter row of a hero in progress) and off the
# cut rows at the bottom of every captured page (612 and lower); 300..560 crossed the
# free "Crafting Station" there.
# At the end of the list the town hall row lies at 544..642 (e01 p5/p6, e06): the swipes
# that prove the end and lead back from there take the higher path 260..520 instead
# (``*_HIGH``); a page is swiped on the first path that keeps off every row not plain.
# With two rows in progress on top (p1_busy2, 18.12.) the "New" rows lie at 244..307 and
# 309..367 and both paths cross one: the lower path 380..590 (``*_LOW``, a move of about
# 210 px) keeps off them and off the wall row at 597..654 below. With three rows in
# progress the "New" rows lie at 289..352 and 354..412 and the low path crosses the
# second: the bottom path 420..630 (``*_BOTTOM``, also 210 px) keeps off them and off the
# cut row at 642 and lower. Four or five rows in progress leave no band of 210 px free.
# With four rows in progress (busy4, live 19.12.) the "New" rows lie at 333..390 and
# 398..456 and every path above crosses one; the only plain rows below them are the
# Minion Prince (490..547) and the Grand Warden (556..613) under the header 456..488:
# the short path 496..604 (``*_SHORT``, about 108 px) presses and releases on them and
# crosses nothing else. It is tried last, so it never replaces a longer page.
SWIPE_X = 950
SWIPE_FORWARD = (Point(SWIPE_X, 596), Point(SWIPE_X, 336))
SWIPE_BACK = (Point(SWIPE_X, 336), Point(SWIPE_X, 596))
SWIPE_FORWARD_HIGH = (Point(SWIPE_X, 520), Point(SWIPE_X, 260))
SWIPE_BACK_HIGH = (Point(SWIPE_X, 260), Point(SWIPE_X, 520))
SWIPE_FORWARD_LOW = (Point(SWIPE_X, 590), Point(SWIPE_X, 380))
SWIPE_BACK_LOW = (Point(SWIPE_X, 380), Point(SWIPE_X, 590))
SWIPE_FORWARD_BOTTOM = (Point(SWIPE_X, 630), Point(SWIPE_X, 420))
SWIPE_BACK_BOTTOM = (Point(SWIPE_X, 420), Point(SWIPE_X, 630))
SWIPE_FORWARD_SHORT = (Point(SWIPE_X, 604), Point(SWIPE_X, 496))
SWIPE_BACK_SHORT = (Point(SWIPE_X, 496), Point(SWIPE_X, 604))
SWIPE_MS = 300
# A swipe's start, end and path keep this distance to a row that must not be touched.
SWIPE_MARGIN = 4

# -- "Turn on notifications to know when it's done" (live 23.12.) ---------------------------
# "Not now" and the green "Yes" (never tapped).
NOTICE_NO_POINT = Point(476, 504)
NOTICE_NO_TEMPLATE = "dialog/not_now_en.png"
NOTICE_NO_AREA = Region(411, 485, 130, 38)
NOTICE_FORBIDDEN: Mapping[str, Region] = {"yes": Region(620, 462, 182, 87)}

# -- Dialogs opened from the menu ----------------------------------------------------------
# Building and hero dialogs: upgrade_layout.CONFIRM_POINT and DIALOG_X_POINT.
# "Upgrade Locked" (town hall, e10): its X and its green "Okay" (never tapped).
TH_BLOCKED_X_POINT = Point(963, 99)
TH_BLOCKED_X_TEMPLATE = "menu/th_blocked_x.png"
TH_BLOCKED_X_AREA = Region(915, 60, 95, 80)
TH_BLOCKED_TITLE_TEMPLATE = "menu/th_locked_title_en.png"
TH_BLOCKED_TITLE_AREA = Region(300, 60, 600, 75)
# "Supercharge" and "(Locked)" windows: the banner, both confirms and "Go" (25.12.).
REFUSED_FORBIDDEN: Mapping[str, Region] = {"buttons": Region(555, 505, 588, 205)}
TH_BLOCKED_FORBIDDEN: Mapping[str, Region] = {"okay": Region(505, 558, 192, 95)}

# -- Placing a new building (village layout, menu closed, c8) -------------------------------
# The red X (cancel) and the green check (confirm) side by side over the building. Where
# they are depends on the free spot the game picked: they are searched over the map.
PLACE_CANCEL_TEMPLATE = "menu/place_cancel.png"
PLACE_CONFIRM_TEMPLATE = "menu/place_confirm.png"
PLACE_AREA = Region(40, 50, 1020, 560)
# The check's template lies this far right of the X's (c8: 443 and 533, same y).
PLACE_PAIR_DX = 90
PLACE_PAIR_TOLERANCE = 4
# Share of the check's box that must be green (a grey or red check: invalid spot).
PLACE_GREEN_MIN_SHARE = 0.5
# A located button must not move more than this between two looks.
PLACE_SAME_PX = 3

# Template matches of the screens above.
LOCATE_MIN_SCORE = 0.9
LOCATE_MAX_DIFF = 20.0
# The small builder face in a 16:9 picture, which is always scaled: 0.873 to 0.906 on the
# pictures of 27.12. at sizes from 1147x645 to 1613x907; at its place without it 0.45 at most.
# The mean difference (15 there, a dimmed one has more than 60) keeps its limit.
WIDE_FACE_MIN_SCORE = 0.8
