"""The look at the own army before an attack of the war: only a full one goes.

On 29.12.2026 the connection broke while the editor was open: the sign of it lay on the number
of the spells, and the attack was given up. That was right, no attack may begin without a
connection, but it may come back: so a number that cannot be read is looked at for longer.
"""

from cocbot.castle_look import Fill, castle_fill
from cocbot.castle_request import ASK, FIELD, SEND, CastleRequest, CastleStatus
from cocbot.castle_request import _Stop as ArmyStop
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.events import error_text
from cocbot.ranked_look import RankedArmy, army_counts
from cocbot.state import Screen

# So long two equal looks at the army are waited for: one that is not full, one with a number
# that cannot be read.
ARMY_S, UNREAD_S = 4.0, 30.0


class ArmyLook(CastleRequest):
    """The army of the editor. Its way there and back is the one of the clan castle; it has no
    button to ask for troops."""

    without = frozenset({ASK, FIELD, SEND})
    halted = False
    # Only told: an attack does not wait for the troops of the clan.
    castle = Fill.UNKNOWN
    why = ""

    def read(self) -> tuple[RankedArmy | None, bool]:
        """(the army, None when it was not read; whether the village is shown again)."""
        army = None
        try:
            self._open()
            army = self._counts()
        except ArmyStop as stop:
            self.halted, self.why = stop.status is CastleStatus.HALTED, stop.reason
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            self.why = error_text(exc)
        return army, self._leave()

    def _counts(self) -> RankedArmy | None:
        """What two looks in a row say alike. Less than a full army gets ``ARMY_S``, a number
        that cannot be read ``UNREAD_S``: the sign "no connection" lay on the spells. Looks
        that never agree end it, too, and so does an editor that is not shown any more."""
        since = shown = self._clock()
        last: RankedArmy | None = None
        while True:
            self._obey()
            frame = self._device.screenshot()
            now = army_counts(frame) if self._is(frame, Screen.ARMY_EDITOR) else None
            unread = now is not None and not now.full and not now.missing
            clock = self._clock()
            waited = clock - since
            late = waited >= (UNREAD_S if unread else ARMY_S)
            if now is not None and now == last and (now.full or late):
                self.castle = castle_fill(frame)
                return now
            if now is not None:
                shown = clock
            if waited >= UNREAD_S + ARMY_S or clock - shown >= 2 * ARMY_S:
                return None
            last = now
            self._sleep(0.3)
