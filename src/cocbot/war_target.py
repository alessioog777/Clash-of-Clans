"""``cocbot war --target``: finds the one base the user chose, opens its panel and stops.

The pick names a number of one list. Before the panel is opened the war (both clan names) and
the name in the row of that number are compared with the pictures the list was made with, each
with a picture from the same place. On the enemy map any base that is certain is tapped, then
the arrows lead to the number, one base per tap, each read on two equal frames. The open panel
draws names in another way: one that is not alike enough ends as "name_unsure", not "found".

There is no attack here: ``war_attack.AttackHand`` goes on from the open panel, and only when the
user has switched that on. The frame of the panel is kept (``captures/unknown``).
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from cocbot.events import format_event
from cocbot.geometry import Frame, Point
from cocbot.night_hand import Finder
from cocbot.war_files import TargetCode, TargetResult, WarList, write_result
from cocbot.war_hand import LOOK_S, OPEN_S, READ_S, WarEnd, WarStatus
from cocbot.war_layout import BASE_TAPS
from cocbot.war_list import Clans, TeamHand
from cocbot.war_look import WarScreen, details_x, to_enemy, war_look, war_screen
from cocbot.war_names import MIN_HINT, compare_list_names, list_title_likeness, same_title, same_war
from cocbot.war_team import WarPanel, title_name, war_panel

log = logging.getLogger("cocbot.war")

ARROWS = ("panel_left", "panel_right")
# So often in a row an arrow may do nothing.
MISSES = 2

_CODES = {
    WarStatus.UNREADABLE: TargetCode.UNKNOWN_SCREEN,
    WarStatus.STOPPED: TargetCode.STOPPED,
}


def _base(number: int) -> Finder:
    """Where base ``number`` is tapped, while its label is read and no panel is open."""

    def find(frame: Frame) -> Point | None:
        look = war_look(frame)
        if look is None or war_panel(frame) is not None:
            return None
        return BASE_TAPS[number] if any(b.number == number for b in look.bases) else None

    return find


def _arrow(right: bool, number: int) -> Finder:
    """The arrow of the panel, only while it still shows ``number``."""

    def find(frame: Frame) -> Point | None:
        panel = war_panel(frame)
        if panel is None or panel.number != number:
            return None
        return panel.right if right else panel.left

    return find


@dataclass
class TargetHand(TeamHand):
    """``number`` is the user's; nothing here ever chooses another one."""

    number: int = 0
    clans: Clans | None = None
    # The name in the row of ``number``, as the list showed it.
    name: Frame | None = None
    enemies: int = 0
    code: TargetCode | None = None

    def ended(self, code: TargetCode, why: str) -> WarEnd:
        self.code = code
        return WarEnd(WarStatus.DONE, why)

    def visit(self) -> None:
        self.own_map()
        pair = self.clan_pair()
        if self.clans is None or not same_war(pair, self.clans):
            raise self.ended(TargetCode.OTHER_WAR, "another war than the list is of")
        self.open_team()
        self._check_name()
        self.go("details_x", details_x, lambda shot: war_screen(shot) is WarScreen.MAP_OWN)
        self.go("to_enemy", to_enemy, lambda shot: war_screen(shot) is WarScreen.MAP_ENEMY)
        frame, panel = self._reach(self._open_panel())
        sure = self._keep(frame, panel)
        self.code = TargetCode.FOUND if sure else TargetCode.NAME_UNSURE

    def _check_name(self) -> None:
        page = self.pages(self.number)[-1]
        row = next((row for row in page.rows if row.number == self.number), None)
        if row is None:
            self.save(self.device.screenshot(), "war_team")
            raise self.ended(TargetCode.NOT_REACHED, "the number is not in the list any more")
        # None: no name can be seen, then or now. ``_keep`` does not call that base sure.
        if self.name is None or compare_list_names(row.name, self.name) is False:
            raise self.ended(TargetCode.OTHER_NAME, "another name stands behind the number")
        self.name = row.name

    # -- the panel -----------------------------------------------------------------------
    def _open_panel(self) -> int:
        """Tap the certain base nearest to the number; any will do. Returns its number."""
        self.map_to_top()
        for near in sorted(BASE_TAPS, key=lambda n: abs(n - self.number)):
            self.check_halt()
            if not self.press(f"base_{near}", _base(near)):
                continue
            _, open_ = self.wait(lambda shot: war_panel(shot) is not None, OPEN_S)
            if open_:
                return near
        raise self.lost(self.device.screenshot(), "the panel of a base did not open")

    def _panel(self) -> tuple[Frame, WarPanel]:
        """The panel as two frames in a row show it, with a number that is certain."""
        deadline = self.clock() + READ_S
        last: WarPanel | None = None
        while True:
            frame = self.device.screenshot()
            panel = war_panel(frame)
            if panel is not None and panel.number is not None and last is not None:
                if panel.number == last.number and same_title(panel.title, last.title):
                    return frame, panel
            if self.clock() >= deadline:
                raise self.lost(frame, "the panel of the base cannot be read")
            last = panel
            self.sleep(LOOK_S)

    def _reach(self, opened: int) -> tuple[Frame, WarPanel]:
        """From the panel of base ``opened`` arrow by arrow to ``number``. Whatever is not the
        next number ends it."""
        for arrow in ARROWS:
            self.tapper.limit(arrow, max(self.enemies, self.number))
        misses = 0
        frame, panel = self._panel()
        if panel.number != opened:
            raise self._not_reached(frame, f"number {panel.number} opened instead of {opened}")
        while panel.number != self.number:
            assert panel.number is not None
            at, right = panel.number, self.number > panel.number
            kind = ARROWS[right]
            self.check_halt()
            if self.tapper.left(kind) <= 0 or not self.press(kind, _arrow(right, at)):
                raise self._not_reached(frame, f"no arrow leads on from number {at}")
            self.wait(lambda shot, at=at: _number(shot) not in (None, at), OPEN_S)
            frame, panel = self._panel()
            misses = misses + 1 if panel.number == at else 0
            if misses >= MISSES:
                raise self._not_reached(frame, f"the arrow does not leave number {at}")
            if panel.number not in (at, at + (1 if right else -1)):
                raise self._not_reached(frame, f"number {panel.number} came after {at}")
        return frame, panel

    def _not_reached(self, frame: Frame, why: str) -> WarEnd:
        self.save(frame, "war_unexpected")
        return self.ended(TargetCode.NOT_REACHED, why)

    def _keep(self, frame: Frame, panel: WarPanel) -> bool:
        """Save the panel. Returns whether its name is like the one of the list."""
        self.save(frame, "war_panel")
        title = title_name(panel.title)
        assert self.name is not None
        alike = 0.0 if title is None else list_title_likeness(self.name, title)
        log.info(
            format_event(
                "war_target",
                number=self.number,
                attack=panel.attack.value,
                likeness=f"{alike:.2f}",
                sure=alike >= MIN_HINT,
            )
        )
        return alike >= MIN_HINT

    @property
    def outcome(self) -> TargetCode:
        """How the job ended, after ``run``."""
        return self.code or _CODES.get(self.result.status, TargetCode.FAILED)


def _number(frame: Frame) -> int | None:
    panel = war_panel(frame)
    return None if panel is None else panel.number


def report(
    directory: Path,
    war_list: WarList | None,
    pick_id: str,
    code: TargetCode,
    now: float,
    number: int | None = None,
    said: tuple[int | None, int | None] = (None, None),
) -> None:
    """Tell the panel how the job ended; ``said``: stars and percent of an attack. Raises
    ``OSError``."""
    log.info(format_event("war_target_end", code=code.value, number=number or "-"))
    if war_list is None:
        return
    earlier = war_list.result
    if code is TargetCode.USED and earlier is not None and earlier.pick_id == pick_id:
        return  # the job that used the pick has already said how it ended
    result = TargetResult(pick_id, code, now, number, *said)
    if not write_result(directory, war_list.list_id, result):
        log.warning(format_event("war_result_dropped", reason="another list by now"))
