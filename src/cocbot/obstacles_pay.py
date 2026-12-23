"""After the "Remove" tap: was exactly the price paid, and is the builder back? No input.

Seen live on 22.12.: 6 500 000 elixir before, 6 499 750 after a bush of 250, the bar gone,
the builder free again within 35 seconds, the gems unchanged. A tree of 7 500 (23.12.) took
longer than ``PROVE_S``: until it is gone it stays selected, with "Cancel" in its bar.
"""

from collections.abc import Callable
from typing import NoReturn

from cocbot.geometry import Frame
from cocbot.obstacles_bar import bar_shown
from cocbot.obstacles_look import Look, Village
from cocbot.obstacles_result import ObstacleEnd, ObstacleStatus, Removed
from cocbot.obstacles_vision import Obstacle, still_there
from cocbot.upgrade_tap import EITHER

LOOK_S = 0.5
PROVE_S = 10.0
# After exactly the price was paid: how long the builder may work with the bar shown.
WORK_S = 90.0

Saver = Callable[[Frame, str], None]


class Payment:
    """One instance per call; it knows the gem counter from the call's first look on."""

    def __init__(
        self,
        village: Village,
        gems: int | None,
        *,
        save: Saver,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
    ) -> None:
        self._village = village
        self._gems = gems
        self._save = save
        self._sleep = sleep
        self._clock = clock

    def proven(self, before: Look, item: Removed) -> bool:
        """True: the bar is gone and the storage fell by exactly the price. False: the bar
        stayed and nothing was paid. Both on two equal looks in a row; anything else ends
        the call as unverified."""
        had = before.hud[item.resource]
        assert had is not None
        started = self._clock()
        deadline = started + PROVE_S
        frame = before.frame
        seen: tuple[int | None, int | None, bool] | None = None
        agreed = False
        while self._clock() < deadline:
            self._sleep(LOOK_S)
            frame = self._village.tapper.shot()
            if self._village.tapper.home(frame, selected=EITHER, view=False):
                seen, agreed = None, False
                continue
            hud = self._village.hud(frame)
            last, seen = seen, (hud.get(item.resource), hud.get("gems"), bar_shown(frame))
            agreed = seen == last
            if agreed:
                self._check_gems(seen[1], frame)
                if seen[0] == had - item.price:
                    if not seen[2]:
                        return True
                    deadline = started + WORK_S  # nothing is tapped while "Cancel" is shown
        if agreed and seen is not None and seen[0] == had and seen[2]:
            return False
        self._save(frame, "obstacles_unverified")
        shown = "the village not seen" if seen is None else f"last {seen[0]}, bar {seen[2]}"
        raise ObstacleEnd(
            ObstacleStatus.UNVERIFIED, f"{item.resource} {had}, price {item.price}, {shown}"
        )

    def _check_gems(self, gems: int | None, frame: Frame) -> None:
        """Two looks agreed on ``gems``. Fewer than before is the one thing that must never
        happen; more is the gift some obstacles hold."""
        if gems is None:
            return
        if self._gems is not None and gems < self._gems:
            self._danger(gems, frame)
        self._gems = gems

    def _danger(self, gems: int, frame: Frame) -> NoReturn:
        self._save(frame, "obstacles_gems")
        raise ObstacleEnd(ObstacleStatus.DANGER, f"the gems fell from {self._gems} to {gems}")

    def builder_back(self, obstacle: Obstacle, free: int, wait_s: float) -> bool:
        """Whether, within ``wait_s``, ``free`` builders are free again and the obstacle is
        gone. An unread count or another screen is waited out."""
        deadline = self._clock() + wait_s
        while True:
            look = self._village.look()
            if look.free is not None and look.free >= free:
                fit = self._village.tapper.view(look.frame)
                if not (fit.ok and still_there(look.frame, fit, obstacle)):
                    return True
            if self._clock() >= deadline:
                return False
            self._sleep(2 * LOOK_S)
