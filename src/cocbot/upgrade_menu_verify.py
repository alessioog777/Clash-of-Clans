"""M9 of the menu routine (``upgrade_menu_flow``): proving a confirmed purchase. No input.

On the menu or the village (either HUD layout) the counter of the paying resource must
drop by exactly the price and the free builders by ``taken`` (a wall: none), read alike on
two looks. A counter that stayed unreadable for the whole wait ends ``UNREAD``: the empty
part of its bar is transparent, and the waterfall behind it hid the digits (live 23.12.);
its crop is saved and ``MenuFinish`` looks once more at home.
Any other screen than those and the dialog: capture ``menu_after_confirm``,
``stop_supervised``.
"""

import logging
from collections.abc import Callable, Mapping

from cocbot.geometry import Frame, Region
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_result import UpgradeStatus

log = logging.getLogger("cocbot.upgrade")

# Pause between two looks that must agree.
LOOK_S = 0.5
UNREAD = "the builders were not read twice alike"
# The counters of the menu's and of the village's layout, no player name.
COUNTERS = Region(550, 8, 645, 220)

# Reads the HUD counters of a frame in the layout of its screen (``read_hud``).
HudReader = Callable[[Frame, Screen], Mapping[str, int | None]]
# Reads the builders "F/T" of a frame in the layout of its screen (``read_builders``).
BuilderReader = Callable[[Frame, Screen], tuple[int, int] | None]
Capture = Callable[[Frame, str], None]


def verify_payment(
    tapper: MenuTapper,
    read_hud: HudReader,
    read_builders: BuilderReader,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    verify_s: float,
    capture: Capture | None,
    *,
    resource: str,
    held: int,
    free: int,
    price: int,
    taken: int,
) -> tuple[UpgradeStatus, str, int | None]:
    """``done`` and the free builders read when the counter dropped by exactly ``price``
    and the free builders by ``taken`` within ``verify_s``; else why not (and None)."""

    def paid(frame: Frame, screen: Screen) -> tuple[int | None, int | None]:
        builders = read_builders(frame, screen)
        return read_hud(frame, screen).get(resource), builders[0] if builders else None

    deadline = clock() + verify_s
    seen, odd = "nothing", ""
    while clock() < deadline:
        sleep(LOOK_S)
        frame = tapper.shot()
        screen = tapper.screen(frame)
        if screen is Screen.UPGRADE_DIALOG:
            seen = "the dialog stayed"
            continue
        if screen is Screen.NOTIFICATION_POPUP:
            seen, odd = "the question for notifications stayed", ""
            if tapper.remaining("notice_no") > 0 and tapper.close_notice().sent:
                deadline = clock() + verify_s
            continue
        if screen is Screen.UNKNOWN:
            # A window that fades in or out (live 23.12.: that question): no input, only time.
            seen = odd = f"after the confirm the screen is {screen.value}"
            continue
        odd = ""
        if screen not in (Screen.BUILDER_MENU, Screen.VILLAGE):
            log.warning(format_event("menu_after_confirm", screen=screen.value))
            if capture is not None:
                capture(frame, "menu_after_confirm")
            why = f"after the confirm the screen is {screen.value}"
            return UpgradeStatus.STOP_SUPERVISED, why, None
        first = paid(frame, screen)
        sleep(LOOK_S)
        frame = tapper.shot()
        if tapper.screen(frame) is not screen:
            continue
        second = paid(frame, screen)
        if first[0] is None or first[1] is None or first != second:
            seen = f"the {resource} counter or {UNREAD}"
            continue
        value, builders = first
        # A wall takes no builder; one whose work ended meanwhile is free too (live 23.12.).
        back = taken == 0 and builders > free
        if held - value == price and (free - builders == taken or back):
            log.info(
                format_event(
                    "menu_paid", resource=resource, price=price, builders=builders,
                    **{resource: value},
                )
            )  # fmt: skip
            return UpgradeStatus.DONE, "", builders
        seen = f"{resource} dropped by {held - value}, free builders {free} -> {builders}"
    if odd:
        log.warning(format_event("menu_after_confirm", screen=Screen.UNKNOWN.value))
        if capture is not None:
            capture(tapper.shot(), "menu_after_confirm")
        return UpgradeStatus.STOP_SUPERVISED, odd, None
    if seen.endswith(UNREAD) and capture is not None:
        capture(COUNTERS.crop(tapper.shot()), "menu_counter_unread")
    return UpgradeStatus.UNVERIFIED, seen, None
