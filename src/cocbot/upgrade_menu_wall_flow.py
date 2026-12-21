"""The step between a wall row's tap and the wall dialog (design 5.3, c9).

The tap on a wall row opens no dialog: the game selects one wall of that level and
shows its bar left of the still open menu. ``tap_wall_button`` waits for that bar and
taps its beige "Upgrade" of the paying resource, never anything else of it:

1. within ``wait_s`` two looks in a row show the lit menu with exactly the tapped row
   selected, and the bar of a wall one level below the row's badge with a beige gold
   and a beige elixir button (the paying one at exactly the row's price), the blue ring
   button right of them, no gem (``upgrade_menu_wall.bar_problem``);
2. ``MenuTapper.wall_bar`` re-checks all of it on frames A and B and taps the button.

The village (the menu closed) aborts; any other screen is one never seen there: it is
captured (``menu_wall_unexpected``) and ends the call ``stop_supervised``. A bar that
never passes is captured (``menu_wall_bar``) and aborts. ``wall_cap`` is the most the
wall dialog may ask: the game data's price of the badge's level (halved in a sale).
"""

import logging
from collections.abc import Callable

from cocbot.geometry import Frame, Point
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_caps import expected_price, game_caps
from cocbot.upgrade_menu_listing import same_row
from cocbot.upgrade_menu_snapshot import EVENT_DISCOUNT
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_menu_vision import MenuRow, is_builder_menu, read_page
from cocbot.upgrade_menu_wall import bar_problem, read_wall_bar, wall_button
from cocbot.upgrade_result import UpgradeStatus

log = logging.getLogger("cocbot.upgrade")

LOOK_S = 0.5
WALL_ID = "wall"
Capture = Callable[[Frame, str], None]


def wall_cap(row: MenuRow) -> int:
    """The game data's price of the row's badge level (halved with the sale tag); 0 when
    it is not known (no dialog price fits under it)."""
    cost = game_caps().cost(WALL_ID, row.badge)
    if cost is None:
        return 0
    price = expected_price(cost[0], EVENT_DISCOUNT if row.sale else 0.0)
    return price or 0


def selected_problem(frame: Frame, row: MenuRow) -> str:
    page = read_page(frame)
    if page is None:
        return "the menu is not read"
    selected = [other for other in page.rows if other.selected]
    if len(selected) != 1 or not same_row(selected[0], row):
        return "the tapped row is not the one selected row"
    return ""


def bar_check(frame: Frame, row: MenuRow, pay: str) -> str:
    """Why ``frame`` does not show the bar of the wall of ``row`` ready to be paid with
    ``pay`` ("" when it does)."""
    assert row.badge is not None and row.price is not None
    why = bar_problem(read_wall_bar(frame), level=row.badge - 1, resource=pay, price=row.price)
    return why or selected_problem(frame, row)


def wait_bar(
    tapper: MenuTapper,
    check: Callable[[Frame], str],
    *,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    capture: Capture | None,
    wait_s: float,
) -> tuple[UpgradeStatus, str] | None:
    """None once two looks in a row show the lit menu and ``check`` passes on both
    within ``wait_s``; else the status and why the call ends."""
    deadline = clock() + wait_s
    passed, why = 0, "the menu is not lit"
    while True:
        frame = tapper.shot()
        screen = tapper.screen(frame)
        if screen is Screen.VILLAGE:
            return UpgradeStatus.ABORTED, "the menu closed after the wall row tap"
        if screen is not Screen.BUILDER_MENU:
            log.warning(format_event("menu_wall_unexpected", screen=screen.value))
            if capture is not None:
                capture(frame, "menu_wall_unexpected")
            return UpgradeStatus.STOP_SUPERVISED, f"after the wall row tap: {screen.value}"
        why = check(frame) if is_builder_menu(frame) else "the menu is not lit"
        passed = 0 if why else passed + 1
        if passed >= 2:
            return None
        if clock() >= deadline:
            if capture is not None:
                capture(frame, "menu_wall_bar")
            return UpgradeStatus.ABORTED, f"wall bar: {why}"
        sleep(LOOK_S)


def tap_wall_button(
    tapper: MenuTapper,
    row: MenuRow,
    pay: str,
    *,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    capture: Capture | None,
    wait_s: float,
) -> tuple[UpgradeStatus, str] | None:
    """None once the beige button was tapped; else the status and why the call ends."""
    if row.badge is None or row.price is None:
        return UpgradeStatus.ABORTED, "the wall row has no badge or price"
    ended = wait_bar(
        tapper, lambda frame: bar_check(frame, row, pay),
        sleep=sleep, clock=clock, capture=capture, wait_s=wait_s,
    )  # fmt: skip
    if ended is not None:
        return ended

    def locate(frame: Frame) -> Point | None:
        if selected_problem(frame, row):
            return None
        return wall_button(frame, level=row.badge - 1, resource=pay, price=row.price)

    outcome = tapper.wall_bar(locate, f"{pay}:{row.price}")
    if not outcome.sent:
        return UpgradeStatus.ABORTED, f"the wall button tap was withheld: {outcome.why}"
    log.info(format_event("menu_wall_button", level=row.badge - 1, resource=pay, price=row.price))
    return None
