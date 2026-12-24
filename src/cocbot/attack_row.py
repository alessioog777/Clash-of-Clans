"""A row of the same troop, put down in one go (``RowOut``, mixed into ``Battle``)."""

import logging
from collections.abc import Callable, Collection

from cocbot.attack_cards import usable as _usable
from cocbot.attack_cards import used as _used
from cocbot.attack_plan import Timing
from cocbot.attack_tap import AttackTapper
from cocbot.supervisor import format_event
from cocbot.troop_bar import CardState, Slot

log = logging.getLogger("cocbot.attack")


class RowOut:
    _tapper: AttackTapper
    _timing: Timing
    _sleep: Callable[[float], None]
    _card: Callable[[str, Callable[[Slot], bool]], Slot | None]
    _until: Callable[[str, Callable[[Slot], bool]], bool]
    _target: Callable[[int, bool], tuple[str, int] | None]
    _count: Callable[[str, int], None]
    _points_refused: Callable[[Collection[tuple[str, int]]], None]
    _points_took: Callable[[Collection[tuple[str, int]]], None]
    _rows_off = False

    def _row(self, unit: str, numbers: list[int]) -> int:
        """Put one ``unit`` on each of ``numbers`` without waiting for the count after each,
        then count once: how many went out. The caller puts the rest one by one, with every
        check of ``_put_one`` (it is the one that blocks points). Eleven dragons one by one
        took 13 s (live 23.12.); the plan means one line."""
        if self._rows_off:
            return 0
        before = self._card(unit, _usable)
        if before is None or before.state is not CardState.SELECTED or not before.count:
            return 0
        sent, last = 0, ""
        used: set[tuple[str, int]] = set()
        for number in numbers[: before.count]:
            target = self._target(number, False)
            if target is None:
                break
            edge, point = target
            if sent and f"{edge}{point}" == last:
                self._sleep(self._timing.tap_min_interval_s)
            last = f"{edge}{point}"
            if not self._tapper.deploy(unit, edge, point, more=True).sent:
                break
            sent += 1
            used.add(target)
        if not sent:
            return 0
        left = before.count - sent
        self._until(unit, lambda now: _used(now) if left == 0 else now.count == left)
        slot = self._card(unit, lambda now: _used(now) or _usable(now))
        if slot is not None and _used(slot):
            went = sent
        elif slot is not None and slot.count is not None:
            went = max(0, min(sent, before.count - slot.count))
            if not went:
                self._points_refused(used)
        else:
            # Not readable: ``_put_one`` looks on, and ends the step when it stays so.
            went = 0
        self._count(unit, went)
        if went == sent:
            self._points_took(used)
        if went < sent:
            # Which point refused is not known: from here on one by one, which blocks it.
            self._rows_off = True
            log.warning(format_event("attack_row_short", unit=unit, sent=sent, went=went))
        return went
