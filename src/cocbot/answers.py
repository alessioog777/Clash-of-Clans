"""Answers kept for pictures that are looked at again and again. Pure.

Most cards of the troop bar look the same in one frame after the other, down to the last pixel.
``Answers`` keeps what a reader said about them. The key holds all the reader depends on, the
pixels themselves among them: nothing has to be forgotten when a battle ends or the bar moves,
and a picture that differs in one pixel is read anew.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable


class Answers[T]:
    def __init__(self, kept: int) -> None:
        self._kept = kept
        self._answers: OrderedDict[Hashable, T] = OrderedDict()
        self._lock = threading.Lock()

    def of(self, key: Hashable, read: Callable[[], T]) -> T:
        """What ``read`` said for ``key`` the last time, or says now. An error is not kept."""
        with self._lock:
            if key in self._answers:
                self._answers.move_to_end(key)
                return self._answers[key]
        answer = read()
        with self._lock:
            self._answers[key] = answer
            if len(self._answers) > self._kept:
                self._answers.popitem(last=False)
        return answer


class Same:
    """Stands in a key for one object that is not a key itself; keeps it, so that its id is
    not given to another one."""

    def __init__(self, thing: object) -> None:
        self._thing = thing

    def __hash__(self) -> int:
        return id(self._thing)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Same) and other._thing is self._thing
