"""The two small files between ``cocbot war`` and the enemy page of ``cocbot panel``.

``<logs>/war_list.json`` is written by the war jobs: the enemies ``--list`` read, and what
became of the last ``--target``. ``<logs>/war_pick.json`` is written by the panel: the one
base the user chose. A pick belongs to one list (``list_id``) of one war (``war_id``) and is
good for ``PICK_VALID_S`` and for one use: ``take_pick`` renames the file before anything
is done with it. Whatever is not exactly as expected counts as not there.

The names of players stay in these files; they never go into a log line.
"""

import hashlib
import json
import math
import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path

from cocbot.control_files import new_id, write_json

LIST_FILE = "war_list.json"
PICK_FILE = "war_pick.json"
VERSION = 1
PICK_VALID_S = 300.0
MAX_BASES = 50
MAX_STARS = 3
# The game allows 15 characters; one of them may consist of several code points.
MAX_NAME = 60
# 50 bases with the longest names, every character escaped, take about 40 KiB.
_MAX_BYTES = 65536
# How long the marker of a used pick stays: far longer than the pick itself is good for.
_MARKER_S = 86400.0
_ID_RE = re.compile(r"[0-9a-f]{32}")
_WAR_ID_RE = re.compile(r"[0-9a-f]{64}")


class ListPhase(StrEnum):
    """The phase the header of the war map named (the values of ``war_look.WarPhase``)."""

    PREPARATION = "preparation"
    BATTLE = "battle"
    ENDED = "ended"
    UNKNOWN = "unknown"


class TargetCode(StrEnum):
    """How a ``--target`` job ended. An attack was used in ``ATTACKED`` and ``NO_TROOPS`` and
    perhaps in ``ATTACK_UNSURE``, in no other."""

    # The base was found again and its panel is the chosen one. The job stops there.
    FOUND = "found"
    # The panel of the number is open, but its name is not like that of the list. The two
    # draw a name differently, so it may be the right one: not for sure.
    NAME_UNSURE = "name_unsure"
    # The pick file: none (or damaged), of another list or war, too old, used before.
    NO_PICK = "no_pick"
    OTHER_LIST = "other_list"
    EXPIRED = "expired"
    USED = "used"
    # The pick could not be marked as used, so nothing may be done with it.
    NOT_CLAIMED = "not_claimed"
    # The game: another war, the number not reached, another name behind the number.
    OTHER_WAR = "other_war"
    NOT_REACHED = "not_reached"
    OTHER_NAME = "other_name"
    UNKNOWN_SCREEN = "unknown_screen"
    # The user asked for a stop or a pause.
    STOPPED = "stopped"
    FAILED = "failed"
    # With ``--attack`` only. The battle was played and its end was seen.
    ATTACKED = "attacked"
    # The battle is over, and no troop was put down in it.
    NO_TROOPS = "no_troops"
    # "Attack!" was tapped and no end was seen, or not even a beginning: the user looks.
    ATTACK_UNSURE = "attack_unsure"
    # The base is found, but something of what an attack needs was not certain.
    NOT_ATTACKED = "not_attacked"
    ARMY_NOT_FULL = "army_not_full"


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise ValueError(f"war file: {what}")


def _is_int(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _is_time(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0  # type: ignore[arg-type]


def is_pick_id(value: object) -> bool:
    """Whether ``value`` is an id of this module (pick or list)."""
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def _is_war_id(value: object) -> bool:
    return isinstance(value, str) and _WAR_ID_RE.fullmatch(value) is not None


def clean_name(text: str) -> str | None:
    """``text`` as one printable line without control or direction characters (a name must
    not steer the console), cut to ``MAX_NAME``; None when nothing is left."""
    shown = "".join(c if c.isprintable() else " " if c.isspace() else "" for c in text)
    # Composed last: what is left out may have stood between a letter and its accent.
    shown = unicodedata.normalize("NFC", " ".join(shown.split()))
    return shown[:MAX_NAME].strip() or None


def war_identity(own_name_crop: bytes, enemy_name_crop: bytes) -> str:
    """The id of a war: a digest of the two files with the clan-name crops. It proves that
    the crops on the disk are those the list was made with; whether the game still shows
    the same war is a comparison of pictures."""
    digest = hashlib.sha256()
    for crop in (own_name_crop, enemy_name_crop):
        digest.update(len(crop).to_bytes(8, "big") + crop)
    return digest.hexdigest()


@dataclass(frozen=True)
class WarBase:
    number: int
    # None: not read for certain. Never taken for 0.
    stars: int | None = None
    # As read by the text recognition: for the eyes only, the number names the base.
    name: str | None = None

    def __post_init__(self) -> None:
        _need(_is_int(self.number, 1, MAX_BASES), "number")
        _need(self.stars is None or _is_int(self.stars, 0, MAX_STARS), "stars")
        good = self.name is None or (
            isinstance(self.name, str) and clean_name(self.name) == self.name
        )
        _need(good, "name")


@dataclass(frozen=True)
class TargetResult:
    """The end of one ``--target`` job. ``number``: the base it was about, if known."""

    pick_id: str
    code: TargetCode
    at: float
    number: int | None = None
    # What the result window of an attack said; None: no attack, or not read.
    stars: int | None = None
    percent: int | None = None

    def __post_init__(self) -> None:
        _need(self.stars is None or _is_int(self.stars, 0, MAX_STARS), "stars")
        _need(self.percent is None or _is_int(self.percent, 0, 100), "percent")
        _need(is_pick_id(self.pick_id), "pick_id")
        _need(isinstance(self.code, TargetCode), "code")
        _need(_is_time(self.at), "at")
        _need(self.number is None or _is_int(self.number, 1, MAX_BASES), "number")


@dataclass(frozen=True)
class WarList:
    list_id: str
    war_id: str
    at: float
    phase: ListPhase
    # True: we only watch. False: proven to be in the line-up. None: not read.
    spectator: bool | None
    # An attack is possible: battle day and line-up are both proven, all enemies are read.
    armed: bool
    # Every enemy of the war is in ``bases``.
    complete: bool
    # In the order of their numbers.
    bases: tuple[WarBase, ...]
    result: TargetResult | None = None

    def __post_init__(self) -> None:
        _need(is_pick_id(self.list_id), "list_id")
        _need(_is_war_id(self.war_id), "war_id")
        _need(_is_time(self.at), "at")
        _need(isinstance(self.phase, ListPhase), "phase")
        _need(self.spectator is None or type(self.spectator) is bool, "spectator")
        _need(type(self.armed) is bool and type(self.complete) is bool, "flags")
        _need(isinstance(self.bases, tuple), "bases")
        numbers = [base.number for base in self.bases]
        _need(numbers == sorted(set(numbers)), "numbers twice or out of order")
        if self.complete:
            _need(bool(numbers) and numbers[-1] == len(numbers), "a gap in a complete list")
        proven = self.phase is ListPhase.BATTLE and self.spectator is False and self.complete
        _need(not self.armed or proven, "armed without proof")

    def base(self, number: int) -> WarBase | None:
        return next((base for base in self.bases if base.number == number), None)


@dataclass(frozen=True)
class WarPick:
    id: str
    list_id: str
    war_id: str
    number: int
    at: float

    def __post_init__(self) -> None:
        _need(is_pick_id(self.id) and is_pick_id(self.list_id), "id")
        _need(_is_war_id(self.war_id), "war_id")
        _need(_is_int(self.number, 1, MAX_BASES), "number")
        _need(_is_time(self.at), "at")


def _read(path: Path) -> dict[str, object] | None:
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        return None
    return data if data.pop("version") == VERSION else None


def _build[T](make: Callable[[], T]) -> T | None:
    """None for a wrong value (``ValueError``) and for a missing or unknown key or a list in
    the place of an object (``TypeError``, ``KeyError``)."""
    try:
        return make()
    except (ValueError, TypeError, KeyError):
        return None


def write_list(directory: Path, war_list: WarList) -> None:
    """Replaces the last list. Raises ``OSError``."""
    write_json(directory / LIST_FILE, {"version": VERSION, **asdict(war_list)})


def _list_from(data: dict[str, object]) -> WarList:
    fields = dict(data)
    phase, bases, result = fields.pop("phase"), fields.pop("bases"), fields.pop("result")
    _need(isinstance(bases, list) and len(bases) <= MAX_BASES, "bases")
    for base in bases:  # type: ignore[attr-defined]
        _need(set(base) == {"number", "stars", "name"}, "base")
    if result is not None:
        # One from before the attacks has neither stars nor percent.
        _need({"pick_id", "code", "at", "number"} <= set(result), "result")  # type: ignore[call-overload]
        result = TargetResult(**{**result, "code": TargetCode(result["code"])})  # type: ignore
    return WarList(
        phase=ListPhase(phase),  # type: ignore[arg-type]
        bases=tuple(WarBase(**base) for base in bases),  # type: ignore[attr-defined]
        result=result,  # type: ignore[arg-type]
        **fields,  # type: ignore[arg-type]
    )


def read_list(directory: Path) -> WarList | None:
    data = _read(directory / LIST_FILE)
    return None if data is None else _build(lambda: _list_from(data))


def write_result(directory: Path, list_id: str, result: TargetResult) -> bool:
    """Put the end of a target job into the list it was about. False: the file holds another
    list by now, or none; then nothing is written. Raises ``OSError``."""
    war_list = read_list(directory)
    if war_list is None or war_list.list_id != list_id:
        return False
    write_list(directory, replace(war_list, result=result))
    return True


def _used_path(directory: Path, pick_id: str) -> Path:
    return directory / f"war_pick.{pick_id}.used"


def _drop_old_markers(directory: Path, now: float) -> None:
    for path in directory.glob("war_pick.*.used"):
        try:
            if now - path.stat().st_mtime > _MARKER_S:
                path.unlink()
        except OSError:
            continue


def write_pick(directory: Path, war_list: WarList, number: int, at: float) -> WarPick:
    """The user chose base ``number`` of ``war_list``; replaces an earlier pick.

    Raises ``ValueError`` when the list has no such base, and ``OSError``."""
    _need(war_list.base(number) is not None, "the picked number is not in the list")
    pick = WarPick(new_id(), war_list.list_id, war_list.war_id, number, at)
    write_json(directory / PICK_FILE, {"version": VERSION, **asdict(pick)})
    _drop_old_markers(directory, at)
    return pick


def drop_pick(directory: Path, pick_id: str) -> None:
    """The user takes the pick ``pick_id`` back: a job that has not used it yet finds none
    and does nothing. Raises ``OSError``."""
    pick = read_pick(directory)
    if pick is not None and pick.id == pick_id:
        (directory / PICK_FILE).unlink(missing_ok=True)


def read_pick(directory: Path) -> WarPick | None:
    return _pick(directory / PICK_FILE)


def _pick(path: Path) -> WarPick | None:
    data = _read(path)
    return None if data is None else _build(lambda: WarPick(**data))  # type: ignore[arg-type]


def take_pick(directory: Path, pick_id: str, war_list: WarList | None, now: float) -> (
    WarPick | TargetCode
):  # fmt: skip
    """Use up the pick ``pick_id`` for a target job, before the job does anything.

    Returns the pick only when it is the one the job was started for, belongs to
    ``war_list`` and is not older than ``PICK_VALID_S``; otherwise the reason. A pick of
    another id stays, since another job may be on its way for it; any other refusal uses
    the pick up as well.
    """
    if not is_pick_id(pick_id):
        return TargetCode.NO_PICK
    path, used = directory / PICK_FILE, _used_path(directory, pick_id)
    if used.exists():
        return TargetCode.USED
    pick = _pick(path)
    if pick is None or pick.id != pick_id:
        return TargetCode.NO_PICK
    try:
        os.rename(path, used)
    except OSError:
        return TargetCode.NOT_CLAIMED
    if _pick(used) != pick:  # replaced between the look and the claim
        return TargetCode.NO_PICK
    # A time in the future is a changed clock: the age is not known then.
    if not 0 <= now - pick.at <= PICK_VALID_S:
        return TargetCode.EXPIRED
    if war_list is None or (pick.list_id, pick.war_id) != (war_list.list_id, war_list.war_id):
        return TargetCode.OTHER_LIST
    return pick if war_list.base(pick.number) is not None else TargetCode.OTHER_LIST
