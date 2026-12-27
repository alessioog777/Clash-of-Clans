"""The two small files between ``cocbot run`` and ``cocbot panel``.

``<logs>/run_state.json`` is written by the run: who it is (``run_id``, ``pid``, mode) and
what it does about the last request. ``<logs>/control.json`` is written by the panel: one
request (pause, resume, stop) addressed to one ``run_id``, so an old request never reaches
a later run. Both are replaced in one step and checked when read; whatever is not exactly
as expected counts as not there.
"""

import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from types import NoneType

CONTROL_FILE = "control.json"
STATE_FILE = "run_state.json"
VERSION = 1
# How the reason of an ended war job begins; its ``WarStatus`` follows.
WAR_REASON = "war:"
# The same for ``cocbot run --once``; one of these follows. "limit": all battles of the day in
# the night village are fought. "interrupted": it may have fought, and is not made again.
ONCE_REASON = "once:"
ONCE_ENDS = ("done", "no_battle", "interrupted", "limit")
# The same for ``cocbot run --ranked``: the attacks asked for are made ("done"), or why not.
# "none_left", "not_signed_up", "not_open" (the card says nothing known: the tournament may be
# over), "not_ranked" (another army window), "army_not_full" and "no_battle": no attack was
# begun since the last one listed in ``ranked.json``. "interrupted": cut off during a battle.
# "unsure": a battle did not go as it should, or the game does not count it. "count_unread": the
# battles went as they should, only the card was not read after the last one.
RANKED_REASON = "ranked:"
RANKED_ENDS = (
    "done", "none_left", "not_signed_up", "not_open", "not_ranked", "army_not_full", "no_battle",
    "interrupted", "unsure", "count_unread",
)  # fmt: skip
FIX_SCREEN = "--fix-screen"
# The switches of ``cocbot run`` that make up the kind of a run.
RUN_SWITCHES = (
    "--attack", "--upgrade", "--walls-only", "--items", "--army", "--research", "--night",
    "--night-farm", "--once", "--ranked", FIX_SCREEN,
)  # fmt: skip
# ``--castle`` or ``--no-castle``: the user's choice in the window about ``[castle] enabled``. No
# part of the kind of a run: every start asks for it anew.
CASTLE, NO_CASTLE = "--castle", "--no-castle"
_MAX_BYTES = 8192
_ID_RE = re.compile(r"[0-9a-f]{32}")
# Windows refuses to replace a file in the moment another process reads it.
_REPLACE_TRIES = 5
_REPLACE_WAIT_S = 0.02


class ControlAction(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    STOP = "stop"


class Phase(StrEnum):
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass(frozen=True)
class ControlRequest:
    id: str
    run_id: str
    action: ControlAction
    # Wall clock time of the request (seconds since the epoch), for the log and the panel.
    at: float


@dataclass(frozen=True)
class RunState:
    """What a run says about itself. ``since`` is wall clock time (epoch seconds)."""

    run_id: str
    pid: int
    since: float
    attack: bool
    dry_run: bool
    phase: Phase
    # The last request the run read, and whether it was carried out already.
    request_id: str = ""
    request_done: bool = True
    # Why the run ended ("" while it runs).
    reason: str = ""
    # ``--night``. A run of an older version does not write it.
    night: bool = False
    # A job of ``cocbot war``, not a ``cocbot run``. An older version does not write it.
    war: bool = False
    # The switches of ``cocbot run`` (``RUN_SWITCHES``), so that the panel can start the same
    # kind of run again. None: not known.
    args: str | None = None


def new_id() -> str:
    return uuid.uuid4().hex


def write_json(path: Path, data: dict[str, object]) -> None:
    """Replace ``path`` in one step. Raises ``OSError`` when that is not possible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        for left in reversed(range(_REPLACE_TRIES)):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if not left:
                    raise
                time.sleep(_REPLACE_WAIT_S)
    finally:
        tmp.unlink(missing_ok=True)


def _read_json(path: Path) -> dict[str, object] | None:
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.pop("version", None) != VERSION:
        return None
    return data


def _typed(data: dict[str, object] | None, types: dict[str, type | tuple[type, ...]]) -> bool:
    """Whether ``data`` has exactly the keys of ``types``, each with a value of its type."""
    if data is None or set(data) != set(types):
        return False
    return all(
        isinstance(data[key], kind) and (kind is bool or not isinstance(data[key], bool))
        for key, kind in types.items()
    )


def _is_time(value: object) -> bool:
    """Not in a far year, which Windows cannot count with; ``nan`` is not in the range either."""
    return 0 <= value < 1e10  # type: ignore[operator]


def _is_id(value: object) -> bool:
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def _build[T](make: Callable[[], T]) -> T | None:
    try:
        return make()
    except ValueError:
        return None


def write_request(directory: Path, run_id: str, action: ControlAction, at: float) -> ControlRequest:
    """Ask the run ``run_id`` for ``action``; replaces an earlier request."""
    request = ControlRequest(new_id(), run_id, ControlAction(action), at)
    write_json(directory / CONTROL_FILE, {"version": VERSION, **asdict(request)})
    return request


def read_request(directory: Path) -> ControlRequest | None:
    data = _read_json(directory / CONTROL_FILE)
    if not _typed(data, {"id": str, "run_id": str, "action": str, "at": (int, float)}):
        return None
    assert data is not None
    if not (_is_id(data["id"]) and _is_id(data["run_id"]) and _is_time(data["at"])):
        return None
    action = data.pop("action")
    return _build(lambda: ControlRequest(action=ControlAction(action), **data))  # type: ignore[arg-type]


def write_state(directory: Path, state: RunState) -> None:
    write_json(directory / STATE_FILE, {"version": VERSION, **asdict(state)})


def read_state(directory: Path) -> RunState | None:
    data = _read_json(directory / STATE_FILE)
    if data is not None:
        for key, value in (("night", False), ("war", False), ("args", None)):
            data.setdefault(key, value)
    types = {
        "run_id": str, "pid": int, "since": (int, float), "attack": bool, "dry_run": bool,
        "phase": str, "request_id": str, "request_done": bool, "reason": str,
        "night": bool, "war": bool, "args": (str, NoneType),
    }  # fmt: skip
    if not _typed(data, types):
        return None
    assert data is not None
    if not (_is_id(data["run_id"]) and _is_time(data["since"])) or data["pid"] <= 0:  # type: ignore[operator]
        return None
    phase = data.pop("phase")
    return _build(lambda: RunState(phase=Phase(phase), **data))  # type: ignore[arg-type]
