"""``<logs>/ranked.json``: how the ranked battles of the last ``cocbot run --ranked`` go.

Written by the run at every change, read by the window. ``run_id`` is the one of
``run_state.json``: a file of another run says nothing about this one. An attack is listed from
the moment "Attack!" is sent; its stars stay None until the result was read. A run writes the file
before anything else, so one without attacks says that none was begun.
"""

import json
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cocbot.control_files import RANKED_ENDS, write_json
from cocbot.events import error_text, format_event

log = logging.getLogger("cocbot.ranked")

FILE = "ranked.json"
VERSION = 1
MAX_BYTES = 65536


@dataclass
class RankedAttack:
    # When "Attack!" was sent, in seconds since the epoch.
    at: float
    stars: int | None = None
    percent: int | None = None
    # The battle is over, also when its result was not read.
    finished: bool = False


@dataclass
class RankedStatus:
    run_id: str = ""
    # Of the last write, in seconds since the epoch.
    at: float = 0.0
    # The numbers of the card as last read; None: not read yet.
    used: int | None = None
    total: int | None = None
    attacks: list[RankedAttack] = field(default_factory=list)
    # One of ``RANKED_ENDS``; "" while the run goes on.
    end: str = ""
    # In words, for the log and the user.
    reason: str = ""

    @property
    def stars(self) -> int:
        return sum(attack.stars or 0 for attack in self.attacks)


class StatusFile:
    """Holds the status and writes it; a disk that refuses costs a warning, not a battle."""

    def __init__(self, directory: Path, run_id: str, wall_clock: Callable[[], float]) -> None:
        self._path = directory / FILE
        self._clock = wall_clock
        self.now = RankedStatus(run_id)

    def began(self) -> None:
        self.now.attacks.append(RankedAttack(self._clock()))
        self.save()

    def not_begun(self) -> None:
        """The last "Attack!" was ignored: the village is shown again."""
        self.now.attacks.pop()
        self.save()

    def save(self) -> None:
        self.now.at = self._clock()
        try:
            write_json(self._path, {"version": VERSION, **asdict(self.now)})
        except OSError as exc:
            log.warning(format_event("ranked_status_failed", error=error_text(exc)))
            # What it still says is no longer true, and may hide a battle that goes on.
            with suppress(OSError):
                self._path.unlink(missing_ok=True)


def _whole(value: object) -> bool:
    return value is None or (type(value) is int and value >= 0)


def read_status(directory: Path) -> RankedStatus | None:
    """What the last ranked run wrote; None when there is nothing, or not as expected."""
    try:
        with (directory / FILE).open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
        if not isinstance(data, dict) or data.pop("version", None) != VERSION:
            return None
        attacks = [RankedAttack(**attack) for attack in data.pop("attacks")]
        status = RankedStatus(**data, attacks=attacks)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None
    numbers = [status.used, status.total]
    for attack in attacks:
        numbers += [attack.stars, attack.percent]
    times = [status.at, *(attack.at for attack in attacks)]
    if not all(_whole(number) for number in numbers) or not all(
        type(at) in (int, float) and 0 <= at < 1e10 for at in times
    ):
        return None
    if not all(type(attack.finished) is bool for attack in attacks):
        return None
    texts = (status.run_id, status.end, status.reason)
    if not all(isinstance(text, str) for text in texts) or status.end not in ("", *RANKED_ENDS):
        return None
    return status
