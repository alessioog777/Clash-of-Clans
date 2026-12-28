"""The note about the attack of one pick: ``<logs>/war_attack.<pick id>.json``.

It is made right before the tap on "Attack!" and never removed: where one stands, this pick is
never attacked again, whatever became of it. Nobody's name is in it.
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from cocbot.control_files import write_json
from cocbot.errors import BotError
from cocbot.war_files import WarPick, is_pick_id

VERSION = 1


class NoteError(BotError):
    """The note could not be made, so there is no attack."""

    exit_code = 3


@dataclass
class AttackNote:
    pick_id: str
    war_id: str
    number: int
    began_at: float
    # What the result window said; None: not read.
    stars: int | None = None
    percent: int | None = None
    # The battle was seen to its end.
    finished: bool = False
    # False: "Attack!" was tapped, and then it was proven that nothing had begun.
    begun: bool = True
    reason: str = ""


def note_path(directory: Path, pick_id: str) -> Path:
    if not is_pick_id(pick_id):
        raise NoteError("that is no id of a pick")
    return directory / f"war_attack.{pick_id}.json"


def begin_note(directory: Path, pick: WarPick, now: float) -> AttackNote:
    """Make the note, on the disk when this returns. ``NoteError`` when there is one already
    or it cannot be written: then nothing may be tapped."""
    note = AttackNote(pick.id, pick.war_id, pick.number, now)
    text = json.dumps({"version": VERSION, **asdict(note)})
    try:
        # "x": two of them at the same time cannot both make it.
        with note_path(directory, pick.id).open("x", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        raise NoteError("this pick was attacked before: no second attack") from None
    except OSError as exc:
        raise NoteError(f"the attack cannot be noted, so there is none: {exc}") from exc
    return note


def end_note(directory: Path, note: AttackNote) -> None:
    """Write what became of it. Raises ``OSError``; the note from before stays then."""
    write_json(note_path(directory, note.pick_id), {"version": VERSION, **asdict(note)})


def read_note(directory: Path, pick_id: str) -> AttackNote | None:
    """None when there is none, or none that can be read (it still forbids an attack)."""
    try:
        data = json.loads(note_path(directory, pick_id).read_text(encoding="utf-8"))
        if data.pop("version") != VERSION:
            return None
        return AttackNote(**data)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
