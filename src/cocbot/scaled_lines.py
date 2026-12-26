"""Reading the name line of a list row in a scaled picture (see ``scaled``).

The names of the lists are compared as masks of white letters, one pixel wide in places, so
the 2 to 3 % by which the game draws them larger than at the reference size is too much.
``read_line`` hands the reader copies of the row with the line in other sizes, its first
letter where it was. Every rule of the reader applies to every copy; two copies that name
something different name nothing. All that takes a while, and a list is looked at several
times before anything in it is tapped: the answer for the very same pixels is remembered.
"""

from collections import Counter, OrderedDict
from collections.abc import Callable, Hashable

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame

# The rows of a frame around a row's top that its reader looks at.
ABOVE, BELOW = 6, 46
# The middle of the name line below the row's top: it stays where it is.
MIDDLE = 15
# The factors the line is drawn at: first those, then around the best.
COARSE = (1.02, 1.04, 1.0, 0.98, 0.96)
FINE = (0.01, -0.01, 0.005, -0.005)
SHIFTS = (0.0, 0.4, -0.4)
# A name that is known has scored more than this at the best factor of ``COARSE`` (0.75 and
# more), a name without a mask less (0.69 at most, on the pictures of 25.12.).
HOPELESS = 0.72
# So many copies must say the same.
AGREE = 2
# So many rows are remembered, each by its pixels from so far left of its first letter on.
KEPT, KEPT_LEFT = 64, 60

_answers: OrderedDict[Hashable, object] = OrderedDict()


def _copy(rows: np.ndarray, anchor: int, right: int, factor: float, dy: float) -> np.ndarray:
    middle = ABOVE + MIDDLE
    drawn = cv2.warpAffine(
        rows,
        np.float32([[factor, 0, anchor * (1 - factor)], [0, factor, middle * (1 - factor) + dy]]),
        (rows.shape[1], rows.shape[0]),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    # What stands at the right end of the line (the time) has a size of its own.
    drawn[:, right:] = rows[:, right:]
    return drawn


def read_line[T](
    frame: Frame,
    top: int,
    anchor: int,
    right: int,
    read: Callable[[Frame, int], T],
    known: Callable[[T], tuple[float, object | None]],
    key: Hashable = None,
) -> T:
    """``read(frame, top)`` of the row whose box starts at ``top``, in a scaled picture of
    copies of it: the line starts at ``anchor``, from ``right`` on it is not changed.
    ``known`` says of an answer (its score, what it names or None). ``key`` stands for all
    that ``read`` depends on besides the row; with it the answer is remembered."""
    if not scaled.active() or top < ABOVE or top + BELOW > frame.shape[0]:
        return read(frame, top)
    rows = frame[top - ABOVE : top + BELOW]
    if key is None:
        return _read(frame, top, rows, anchor, right, read, known)
    asked = (key, anchor, right, rows[:, max(anchor - KEPT_LEFT, 0) :].tobytes())
    if asked not in _answers:
        _answers[asked] = _read(frame, top, rows, anchor, right, read, known)
        if len(_answers) > KEPT:
            _answers.popitem(last=False)
    _answers.move_to_end(asked)
    return _answers[asked]  # type: ignore[return-value]


def _read[T](
    frame: Frame,
    top: int,
    rows: np.ndarray,
    anchor: int,
    right: int,
    read: Callable[[Frame, int], T],
    known: Callable[[T], tuple[float, object | None]],
) -> T:
    answers: list[tuple[float, object | None, T]] = []

    def look(factor: float, dy: float) -> float:
        answer = read(_copy(rows, anchor, right, factor, dy), ABOVE)
        score, name = known(answer)
        answers.append((score, name, answer))
        return score

    factor = max(COARSE, key=lambda f: look(f, 0.0))
    if max(answer[0] for answer in answers) >= HOPELESS:
        for step in (0.0, *FINE):
            for dy in SHIFTS:
                if step or dy:
                    look(factor + step, dy)
    best = max(answers, key=lambda answer: answer[0])
    named = Counter(name for _, name, _ in answers if name is not None)
    if len(named) == 1 and named.total() >= AGREE:
        return max((a for a in answers if a[1] is not None), key=lambda answer: answer[0])[2]
    return best[2] if best[1] is None else read(frame, top)
