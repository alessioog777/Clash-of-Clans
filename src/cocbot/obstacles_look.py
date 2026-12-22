"""What the obstacle routine sees of the village before and after a tap; no input here.

``Village.look`` takes one fresh frame and says whether the village is as every step needs
it: the lit village, nothing over it, nothing selected (``obstacles_bar.bar_shown``: also a
bar that ``upgrade_vision.selection`` does not know), enough free builders and the gold,
elixir and gem counters readable. Whatever is unread counts as no.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.obstacles_bar import bar_shown
from cocbot.upgrade_layout import BUILDER_STRIP
from cocbot.upgrade_tap import EITHER, UpgradeTapper

SELECTED = "something is selected"
PAYING = ("gold", "elixir")

ReadHud = Callable[[Frame], dict[str, int | None]]
ReadBuilders = Callable[[Frame], tuple[int, int] | None]


def read_builder_strip(frame: Frame) -> tuple[int, int] | None:
    return read_fraction(frame, BUILDER_STRIP)


@dataclass(frozen=True)
class Look:
    frame: Frame
    # "" when the village is ready; else why not.
    why: str = ""
    free: int | None = None
    hud: dict[str, int | None] = field(default_factory=dict)
    # Whether a bar is shown; None when the frame is not the plain lit village.
    selected: bool | None = None


class Village:
    def __init__(
        self,
        tapper: UpgradeTapper,
        read_hud: ReadHud,
        *,
        min_free: int,
        read_builders: ReadBuilders = read_builder_strip,
    ) -> None:
        # Used for its looks only: every tap of this routine goes through ObstacleTapper.
        self.tapper = tapper
        self._read_hud = read_hud
        self._read_builders = read_builders
        self._min_free = min_free

    def builders(self, frame: Frame) -> int | None:
        counted = self._read_builders(frame)
        return None if counted is None else counted[0]

    def hud(self, frame: Frame) -> dict[str, int | None]:
        return self._read_hud(frame)

    def look(self, *, selected: bool = False) -> Look:
        """One fresh frame; with ``selected`` a bar must be shown instead of none."""
        frame = self.tapper.shot()
        why = self.tapper.home(frame, selected=EITHER, view=False)
        if why:
            return Look(frame, why)
        shown = bar_shown(frame)
        if shown and not selected:
            return Look(frame, SELECTED, selected=True)
        if selected and not shown:
            return Look(frame, "nothing is selected", selected=False)
        free, hud = self.builders(frame), self.hud(frame)
        why = ""
        if free is None:
            why = "the builder count is not readable"
        elif free < self._min_free:
            why = f"{free} free builder(s), {self._min_free} needed"
        else:
            unread = [name for name in (*PAYING, "gems") if hud.get(name) is None]
            why = f"not readable: {', '.join(unread)}" if unread else ""
        return Look(frame, why, free, hud, shown)
