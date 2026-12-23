"""The step between a wall row's tap and the wall dialog (design 5.3, c9).

The tap on a wall row opens no dialog: the game selects one wall of that level and
shows its bar left of the still open menu. ``tap_wall_button`` waits for that bar and
taps its beige "Upgrade" of the paying resource, never anything else of it:

1. within ``wait_s`` two looks in a row show the lit menu with exactly the tapped row
   selected, and the bar of a wall one level below the row's badge with a beige gold
   and a beige elixir button (the paying one at exactly the row's price), the blue ring
   button right of them, no gem (``upgrade_menu_wall.bar_problem``);
   the paying button at the same place on both (the bar stands still);
2. ``MenuTapper.wall_bar`` re-checks all of it on frames A and B and taps the button.
   A single look may miss the price (the button lets the map shine through): when
   frame A or B fails, nothing was sent, its frames are captured
   (``menu_wall_button_a``/``_b``) and step 1 starts again, BUTTON_TRIES times at most.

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
# Tries of the beige button: a single look may miss the price (live 21.12.: 43 of 338
# buttons of captures/en/wall/walls not read on their own), so frame A or B of the tap
# can fail right after two looks passed; each try waits for two passing looks again.
BUTTON_TRIES = 4
# The paying button of two looks in a row at most this far apart (the bar stands still).
SAME_PX = 4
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


def settled_check(row: MenuRow, pay: str) -> Callable[[Frame], str]:
    """``bar_check`` that also wants the paying button where the look before found it:
    two passing looks in a row are then two alike reads of a bar that stands still."""
    assert row.badge is not None and row.price is not None
    level, price = row.badge - 1, row.price
    last: list[Point | None] = [None]

    def check(frame: Frame) -> str:
        bar = read_wall_bar(frame)
        why = bar_problem(bar, level=level, resource=pay, price=price)
        why = why or selected_problem(frame, row)
        point = None if why else next(b.centre for b in bar.buttons if b.resource == pay)
        before, last[0] = last[0], point
        if why or point is None:
            return why
        if before is not None and (
            abs(point.x - before.x) > SAME_PX or abs(point.y - before.y) > SAME_PX
        ):
            return "the bar moved"
        return ""

    return check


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
        if passed == 0 and clock() >= deadline:  # a good look gets its second one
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
    level, price = row.badge - 1, row.price

    def locate(frame: Frame) -> Point | None:
        if selected_problem(frame, row):
            return None
        return wall_button(frame, level=level, resource=pay, price=price)

    why = ""
    for attempt in range(1, BUTTON_TRIES + 1):
        ended = wait_bar(
            tapper, settled_check(row, pay),
            sleep=sleep, clock=clock, capture=capture, wait_s=wait_s,
        )  # fmt: skip
        if ended is not None:
            return ended
        outcome = tapper.wall_bar(locate, f"{pay}:{price}")
        if outcome.sent:
            log.info(format_event("menu_wall_button", level=level, resource=pay, price=price))
            return None
        why = outcome.why
        log.info(format_event("menu_wall_button_missed", attempt=attempt, why=why))
        if capture is not None:
            for name, frame in zip("ab", tapper.looked, strict=False):
                capture(frame, f"menu_wall_button_{name}")
        if attempt < BUTTON_TRIES:
            sleep(LOOK_S)
    return UpgradeStatus.ABORTED, f"the wall button tap was withheld: {why}"
