"""The step of a battle that moves refused deploy points (``EdgeOut``, mixed into
``Battle``); ``enemy_edge`` finds them."""

import logging
from collections.abc import Callable

from cocbot.attack_tap import AttackTapper
from cocbot.errors import InputError, SessionLocked, VisionError
from cocbot.geometry import Frame, Point
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# A point of an edge by its number (from 1), as ``AttackTapper.deploy`` takes it.
Name = tuple[str, int]
Moves = dict[Name, Point]
# What to use instead of the fixed points on this frame.
EdgeFinder = Callable[[Frame], Moves]


class EdgeOut:
    """Mixed into ``Battle``: asks the finder once, before the first spell or troop."""

    _tapper: AttackTapper
    _edge_finder: EdgeFinder | None

    def _move_edge_points(self, look: Callable[[], Frame]) -> None:
        self._tapper.moved = {}
        if self._edge_finder is None or self._tapper.committed:
            return
        try:
            self._tapper.moved = self._edge_finder(look())
        except SessionLocked:
            raise
        except (InputError, VisionError) as exc:
            why = " ".join(str(exc).split())
            log.warning(format_event("edge_points_failed", why=why))
